"""Can this machine reach what the pushes need?  No keys used."""
import json, time, urllib.error, urllib.request

def ask(url):
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'f-scan/1.0'}), timeout=20) as r:
            return r.status, r.read(), time.time() - t
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:200], time.time() - t
    except Exception as e:
        return type(e).__name__, b'', time.time() - t

for name, url in (('Binance futures time', 'https://fapi.binance.com/fapi/v1/time'), ('Binance futures bars', 'https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1h&limit=3'),
                  ('Telegram', 'https://api.telegram.org/'), ('OddsPapi', 'https://api.oddspapi.io/v4/'), ('API-Football', 'https://v3.football.api-sports.io/status')):
    code, body, took = ask(url)
    print('%-22s %s  %.2f s  %s' % (name, code, took, body[:120].decode('utf-8', 'replace') if code != 200 else 'ok'), flush=True)
code, body, _ = ask('https://fapi.binance.com/fapi/v1/time')
if code == 200:
    print('clock difference to Binance: %.1f s' % (json.loads(body)['serverTime'] / 1000 - time.time()))