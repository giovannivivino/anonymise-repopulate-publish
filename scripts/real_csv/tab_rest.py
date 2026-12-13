# Minimal Tableau Cloud REST/VDS helper (PAT from macOS Keychain). See references/real-data-csv.md.
# Set TABLEAU_SERVER (e.g. https://<pod>.online.tableau.com) and TABLEAU_SITE (site contentUrl).
import json, ssl, subprocess, urllib.request, os
CTX = ssl.create_default_context(cafile='/etc/ssl/cert.pem')
BASE = os.environ['TABLEAU_SERVER'].rstrip('/')
SITE = os.environ['TABLEAU_SITE']
V = '3.24'
def kc(s): return subprocess.check_output(['security','find-generic-password','-a',os.environ['USER'],'-s',s,'-w']).decode().strip()
def req(method, url, body=None, token=None, accept='application/json', raw=False, ctype='application/json'):
    h = {'Accept': accept}
    if body is not None: h['Content-Type'] = ctype
    if token: h['X-Tableau-Auth'] = token
    r = urllib.request.Request(url, data=(json.dumps(body).encode() if isinstance(body,(dict,list)) else body), headers=h, method=method)
    with urllib.request.urlopen(r, context=CTX, timeout=600) as resp:
        d = resp.read()
        return d if raw else json.loads(d)
def signin():
    b = {'credentials': {'personalAccessTokenName': kc('tableau-pat-name'), 'personalAccessTokenSecret': kc('tableau-pat-secret'), 'site': {'contentUrl': SITE}}}
    r = req('POST', f'{BASE}/api/{V}/auth/signin', b)['credentials']
    return r['token'], r['site']['id']
