"""Read-only, scoped inspection. Execute over trusted SSH stdin; never install.
No private keys, tokens, target URLs or whole Nginx/WireGuard configs are emitted.
"""
import datetime,glob,http.client,json,pathlib,re,socket,ssl,subprocess,time
result={'at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'memory_samples':[]}
for _ in range(6):
    mem={x.split(':')[0]:int(x.split()[1])*1024 for x in pathlib.Path('/proc/meminfo').read_text().splitlines()}
    result['memory_samples'].append({'available_bytes':mem['MemAvailable'],'swap_total_bytes':mem['SwapTotal']})
    time.sleep(2)
configs=[pathlib.Path(x) for x in glob.glob('/etc/nginx/sites-enabled/*')]+[pathlib.Path('/etc/nginx/nginx.conf')]
certs=set();names=set();present_monitor=False;real_ip_directives=0
for p in configs:
    text=p.read_text()
    certs.update(re.findall(r'^\s*ssl_certificate\s+([^;\s]+)\s*;',text,re.M))
    for value in re.findall(r'^\s*server_name\s+([^;]+);',text,re.M):
        names.update(x for x in value.split() if re.fullmatch(r'[a-zA-Z0-9.-]+',x) and '.' in x)
    real_ip_directives+=len(re.findall(r'^\s*(?:real_ip_header|set_real_ip_from)\s',text,re.M))
result['existing_monitor_server_name']='monitor.gabry.win' in names
result['real_ip_directive_count_in_inspected_files']=real_ip_directives
result['certificates']=[]
for p in sorted(certs):
    # Certificate files only; no ssl_certificate_key path is opened.
    proc=subprocess.run(['openssl','x509','-in',p,'-noout','-dates','-ext','subjectAltName'],capture_output=True,text=True,timeout=5)
    check=subprocess.run(['openssl','x509','-in',p,'-noout','-checkhost','monitor.gabry.win'],capture_output=True,text=True,timeout=5)
    result['certificates'].append({'certificate_basename':pathlib.Path(p).name,'dates_and_sans':proc.stdout.strip(),'covers_dashboard':check.returncode==0 and 'does match certificate' in check.stdout})
# Existing-site canaries: single TLS HEAD each, numeric loopback connection with
# original SNI/name and ordinary certificate validation. Report only status/count.
result['existing_site_canaries']=[]
for index,name in enumerate(sorted(names)[:12],1):
    record={'canary':index}
    try:
        s=ssl.create_default_context().wrap_socket(socket.create_connection(('127.0.0.1',443),timeout=5),server_hostname=name)
        c=http.client.HTTPConnection('127.0.0.1',443,timeout=5);c.sock=s
        c.request('HEAD','/',headers={'Host':name});r=c.getresponse();record['status']=r.status;c.close()
    except (OSError,ssl.SSLError,http.client.HTTPException):record['status']='unavailable_or_tls_mismatch'
    result['existing_site_canaries'].append(record)
result['renewal_timers']=subprocess.run(['systemctl','list-timers','--all','--no-pager','--no-legend','certbot*','acme*'],capture_output=True,text=True,timeout=5).stdout.strip()
result['wireguard_ranges_present']={}
# Retain only AllowedIPs; discard peer public keys and never request showconf.
p=subprocess.run(['wg','show','wg0','allowed-ips'],capture_output=True,text=True,timeout=5)
for cidr in ['192.168.1.0/24','10.172.73.1/32']:
    result['wireguard_ranges_present'][cidr]=cidr in p.stdout
result['wireguard_inspection_exit']=p.returncode
print(json.dumps(result,indent=2))
