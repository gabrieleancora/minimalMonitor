//! Controlled scheduler and Telegram sender exercise; no real Telegram endpoint.
use minimalmonitor::{
    bounds::WorkBounds,
    destination::{Policy, Rule},
    error::Result,
    monitoring::{Family, Kind, MonitorConfig, Status},
    notifications::{Delivery, SendFuture, Sender, SenderHealth, Transport},
    ownership::StateOwner,
    probes::{ProbePermit, Probes},
    scheduler::{self, Clock, SchedulerHealth},
    storage::{
        Storage, StorageClient,
        monitoring::Operation as MonitorOperation,
        notifications::{Operation as NotificationOperation, Value as NotificationValue},
    },
};
use std::{
    collections::VecDeque,
    sync::{
        Arc, Mutex,
        atomic::{AtomicI64, AtomicUsize, Ordering},
    },
    time::Duration,
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};

struct TestClock(AtomicI64);
impl Clock for TestClock {
    fn read(&self) -> Result<(i64, Duration)> {
        let now = self.0.load(Ordering::Acquire);
        Ok((now, Duration::from_millis(now as u64)))
    }
}

struct ControlledTransport {
    outcomes: Mutex<VecDeque<Delivery>>,
    messages: Arc<Mutex<Vec<String>>>,
    storage: StorageClient,
}
impl Transport for ControlledTransport {
    fn send<'a>(&'a self, _chat: i64, text: &'a str, _permit: ProbePermit) -> SendFuture<'a> {
        Box::pin(async move {
            // The scheduler/storage remain usable while this transport is in flight.
            assert_eq!(self.storage.monitors().await.unwrap().len(), 15);
            self.messages.lock().unwrap().push(text.to_owned());
            self.outcomes
                .lock()
                .unwrap()
                .pop_front()
                .unwrap_or(Delivery::Delivered(42))
        })
    }
}

async fn wait_for(client: &StorageClient, streak: u8, status: Status) {
    tokio::time::timeout(Duration::from_secs(8), async {
        loop {
            let monitors = client.monitors().await.unwrap();
            if monitors.len() == 15
                && monitors
                    .iter()
                    .all(|m| m.state.failure_streak == streak && m.state.status == status)
            {
                return;
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    })
    .await
    .unwrap();
}

#[tokio::test]
async fn fifteen_monitor_transitions_survive_telegram_outage_and_rate_limit() {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().join("state");
    let storage = Storage::start(StateOwner::acquire(&root).unwrap())
        .await
        .unwrap();
    let client = storage.client();
    client
        .notifications(NotificationOperation::Startup {
            fingerprint: Some([1; 32]),
            now: 100_000,
        })
        .await
        .unwrap();
    let settings = match client
        .notifications(NotificationOperation::Settings)
        .await
        .unwrap()
    {
        NotificationValue::Settings(settings) => settings,
        _ => panic!("settings"),
    };
    client
        .notifications(NotificationOperation::Configure {
            revision: settings.revision,
            enabled: true,
            chat_id: Some(-1),
            token_present: true,
            now: 100_000,
        })
        .await
        .unwrap();

    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let response_code = Arc::new(AtomicUsize::new(503));
    let code = response_code.clone();
    let server = tokio::spawn(async move {
        let mut tasks = tokio::task::JoinSet::new();
        loop {
            tokio::select! {
                Some(_) = tasks.join_next(), if !tasks.is_empty() => {},
                accepted = listener.accept() => {
                    let (mut stream, _) = accepted.unwrap();
                    let code = code.clone();
                    tasks.spawn(async move {
                        let mut request = [0; 4096];
                        let _ = stream.read(&mut request).await;
                        tokio::time::sleep(Duration::from_millis(25)).await;
                        let response = format!("HTTP/1.1 {} Fixture\r\nContent-Length: 0\r\n\r\n", code.load(Ordering::Acquire));
                        let _ = stream.write_all(response.as_bytes()).await;
                    });
                }
            }
        }
    });
    let policy = Policy::new(vec![Rule {
        cidr: "127.0.0.1/32".into(),
        host: None,
        ports: vec![port],
        all_tcp_ports: false,
        ping: false,
    }])
    .unwrap();
    let bounds = WorkBounds::default();
    let probes = Probes::new(policy, bounds.clone(), vec![]).unwrap();
    let health = SchedulerHealth::default();
    let scheduler_clock = Arc::new(TestClock(AtomicI64::new(100_000)));
    let (stop, receive) = tokio::sync::oneshot::channel();
    let worker = tokio::spawn(scheduler::run_with_clock(
        client.clone(),
        probes,
        health.clone(),
        scheduler_clock.clone(),
        async {
            let _ = receive.await;
        },
    ));
    tokio::time::timeout(Duration::from_secs(3), async {
        while !health.ready(100_000) {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    for i in 0..15 {
        client
            .monitoring(MonitorOperation::Create {
                config: MonitorConfig {
                    name: format!("controlled-{i}"),
                    kind: Kind::Http,
                    target: format!("http://127.0.0.1:{port}/"),
                    port: None,
                    interval_seconds: 60,
                    deadline_seconds: 5,
                    failure_threshold: 3,
                    enabled: true,
                    alerts: true,
                    address_family: Family::Auto,
                    accepted_statuses: vec![[200, 299]],
                },
                now: 100_000,
                jitter_ms: 0,
                key: None,
            })
            .await
            .unwrap();
    }
    wait_for(&client, 1, Status::PendingFailure).await;
    scheduler_clock.0.store(130_000, Ordering::Release);
    wait_for(&client, 2, Status::PendingFailure).await;
    scheduler_clock.0.store(160_000, Ordering::Release);
    wait_for(&client, 3, Status::Down).await;

    let db = rusqlite::Connection::open(root.join("monitor.db")).unwrap();
    let count = |sql: &str| db.query_row(sql, [], |r| r.get::<_, i64>(0)).unwrap();
    assert_eq!(count("SELECT count(*) FROM incidents"), 15);
    assert_eq!(
        count("SELECT count(*) FROM notification_outbox WHERE kind='down' AND state='pending'"),
        15
    );
    let messages = Arc::new(Mutex::new(Vec::new()));
    let sender_clock = Arc::new(AtomicI64::new(165_001));
    let clock_read = sender_clock.clone();
    let mut sender = Sender::new(
        client.clone(),
        ControlledTransport {
            outcomes: Mutex::new(VecDeque::from([
                Delivery::Transient,
                Delivery::RateLimited {
                    retry_after_seconds: 120,
                },
            ])),
            messages: messages.clone(),
            storage: client.clone(),
        },
        bounds,
        SenderHealth {
            token_present: true,
            ..Default::default()
        },
        &url::Url::parse("https://dashboard.invalid/").unwrap(),
    )
    .with_clock(Arc::new(move || Ok(clock_read.load(Ordering::Acquire))));
    sender.tick(165_001).await.unwrap();
    assert_eq!(messages.lock().unwrap().len(), 1);
    assert_eq!(
        count(
            "SELECT count(*) FROM notification_outbox WHERE kind='down' AND state='pending' AND attempts=1"
        ),
        15
    );

    response_code.store(200, Ordering::Release);
    scheduler_clock.0.store(220_000, Ordering::Release);
    wait_for(&client, 0, Status::Up).await;
    assert_eq!(
        count("SELECT count(*) FROM incidents WHERE end_reason='recovered'"),
        15
    );
    assert_eq!(
        count("SELECT count(*) FROM notification_outbox WHERE state='pending'"),
        30
    );
    sender_clock.store(225_000, Ordering::Release);
    sender.tick(225_000).await.unwrap();
    assert_eq!(messages.lock().unwrap().len(), 1);
    sender_clock.store(225_001, Ordering::Release);
    sender.tick(225_001).await.unwrap();
    assert_eq!(messages.lock().unwrap().len(), 2);
    sender_clock.store(345_000, Ordering::Release);
    sender.tick(345_000).await.unwrap();
    assert_eq!(messages.lock().unwrap().len(), 2);
    for now in (345_001..=366_001).step_by(3000) {
        sender_clock.store(now, Ordering::Release);
        sender.tick(now).await.unwrap();
    }
    assert_eq!(
        count("SELECT count(*) FROM notification_outbox WHERE state='delivered'"),
        30
    );
    assert_eq!(
        count("SELECT count(*) FROM notification_outbox WHERE state IN ('pending','sending')"),
        0
    );
    assert!(
        messages
            .lock()
            .unwrap()
            .iter()
            .skip(2)
            .any(|s| s.contains("RESOLVED"))
    );
    assert_eq!(count("SELECT sum(expected) FROM hourly_stats"), 60);
    assert!(health.ready(220_000));
    stop.send(()).unwrap();
    worker.await.unwrap().unwrap();
    server.abort();
    let _ = server.await;
    drop(db);
    storage.shutdown().await.unwrap();
}
