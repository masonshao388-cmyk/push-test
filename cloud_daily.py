"""足球每日账在 GitHub 上跑：一天一次，几分钟。密钥从 GitHub 的 Secrets 来，只在内存里用，不打印、不写进仓库。
MODE=test 只发一条测试消息；MODE=recheck 把昨天重算一遍和账本比，不推送；别的就是正常跑。"""
import csv
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
LEDGER, MODE = ROOT / 'ledger', os.environ.get('MODE') or 'run'
for k in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT', 'ODDSPAPI_KEY'):
    os.environ[k] = os.environ.get(k, '').strip()
missing = [k for k in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT', 'ODDSPAPI_KEY') if not os.environ[k]]
if missing:
    sys.exit('还没填密钥: ' + ', '.join(missing))
sys.path[:0] = [str(ROOT / 'fd'), str(ROOT)]
(ROOT / 'fd' / 'data').mkdir(exist_ok=True)
LEDGER.mkdir(exist_ok=True)
import fetch_prices as P                         # noqa: E402
P.saved_key = lambda: os.environ['ODDSPAPI_KEY']
import daily as D                                # noqa: E402
D.TRIES = 3
D.BOOK, D.STATE, D.LOG = (str(LEDGER / n) for n in ('book.csv', 'state.json', 'daily.log'))


def rows(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


if MODE == 'test':
    try:
        P.Api(P.saved_key()).get('fixtures', sportId=10, statusId=2, language='en', **{'from': '2026-12-30T00:00:00Z', 'to': '2026-12-30T00:10:00Z'})
        print('OddsPapi 密钥可用')
    except P.Stop as e:
        sys.exit('OddsPapi: %s' % e)
    sys.exit(0 if D.tell('【测试，不是信号】足球每日账能从 GitHub 推了，电脑关着也行') else '电报没推出去')
if MODE == 'recheck':
    old, done = rows(D.BOOK), json.loads((LEDGER / 'state.json').read_text(encoding='utf-8'))['done']
    day, tmp = max(done), tempfile.mkdtemp()
    D.BOOK, D.STATE, D.LOG = (os.path.join(tmp, n) for n in ('book.csv', 'state.json', 'daily.log'))
    pathlib.Path(D.STATE).write_text(json.dumps({'done': [d for d in done if d != day]}), encoding='utf-8')
    D.main(quiet=True)
    a, b = [r for r in old if r['日期'] == day], [r for r in rows(D.BOOK) if r['日期'] == day]
    print(day, '账本 %d 条, 重算 %d 条, 一样: %s' % (len(a), len(b), a == b))
    sys.exit(0 if a == b else 1)
D.main()
state = json.loads((LEDGER / 'state.json').read_text(encoding='utf-8'))
yesterday = (D.datetime.now(D.VN) - D.timedelta(days=1)).strftime('%Y-%m-%d')
sys.exit(0 if yesterday in state['done'] and not state.get('wait') else '昨天的账没跑成')