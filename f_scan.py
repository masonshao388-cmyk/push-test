"""原版 F 信号扫描器(每小时整点后跑一次)。只读币安公开行情, 不需要账户或 API 密钥, 不会下单。

原版 F(从以前的推送里逐笔反推, 537 笔全部对上, 不做任何改动):
  USDT 永续的币(不含美股/商品类合约); 1 小时 K 线收盘价比 24 根前涨 >=25%, 且上一根还没到 25%;
  24 小时成交额 >=1000 万 USDT; 下一根开盘做空; 止损 = 成交价 + 2 x ATR(14 根简单平均);
  24 小时后市价平仓; 同一个币有未平的单就不再开。主力时段 = 北京时间工作日 08-12 点。

用法:  python f_scan.py       扫描一次(每次自己回放最近几天, 漏跑几个小时也不影响)
下单量: 设置 F_ACCOUNT(本金 U) 和 F_RISK(每笔打到止损愿意亏本金的百分之几), 每条信号会算出仓位、杠杆上限和保证金。
推送:   2027 年起默认一条都不推。原版F、工作日F、急涨版、方案B、超过B 照常扫描、照常记录, 想收哪个就写进 PUSH_ALSO, 用逗号隔开,
        例如 PUSH_ALSO=急涨版,工作日F(方案B 和超过B 写一个就一起推)。原版F 只推主力时段, 再加 F_PUSH_ALL=1 推全部时段。
        以前的 F_PUSH、PUSH_F、PUSH_B 不再起作用, 因为旧的设置文件里可能写着 PUSH_B=1。
        接机器人: 双击 D:\\results\\设置Tele推送.cmd。
金额:   按模拟账户算, 押 10% 和押 15% 各一个: 从 PAPER_START 开始, 每单押当时余额的 10%(15%), 从高点跌过一半就补一份 PAPER_START,
        每年 1 月 1 日重新开始。方案B 和 超过B 在 scan_plans.py 里, 记录在 组合_记录.csv。
设置方法: 填同目录的 f_scan_config.txt(定时任务也会读), 或用环境变量。每次运行的输出记在 f_scan.log。

补充条件(还没经你确认, 只提示、不过滤, 原版照发): 同时最多持 5 笔主力单; BTC 24 小时跌超 2% 时提示
  (2025 年跳过这种时候明显更好, 2026 年没复现)。
观察中的新规律(只记录, 不建议下): 新1 周末且 BTC 24h 跌超 2% 时, 做空 24h 跌超 15% 的币(3xATR, 持 8h; 2026年1-9月为负);
  新2 工作日 08-12, 做空 24h 涨超 15% 的币(5xATR, 持 72h; 很弱)。
急涨版(2026-12-26 你确认加入, 只记录): 24h 涨幅第一次到 30%、成交额 >=1000 万、BTC 24h 没跌超 2%、最后 1 小时自己涨 >=6%;
  北京时间工作日 08-12 点或周末 14-18 点, 下一根开盘做空; 止损 1.5 x ATR, 止盈 5 倍止损距离, 最多拿 24 小时, 最多同时 5 单。
  它在原版 F 全部跑完之后单独算, 单独记在 急涨版_记录.csv; 它出错也不影响原版 F。
记账: 每笔结束的单子追加到同目录 f_record.csv, 按规则分开, 用来比较实盘成绩。记之前先用 20 天 K 线核对, 防止重复(2026-12-26 修)。
"""
import csv, gzip, json, os, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

API = 'https://fapi.binance.com'
HOUR = 3600_000
COMPLETE = 10_000  # ms after the hour at which the exchange has the closed bar complete (measured 2026-12-26: 6 s not, 9 s yes)
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, 'f_scan.log')
CONFIG = os.path.join(HERE, 'f_scan_config.txt')
TRADFI = set("""TSLA AMZN COIN CRCL HOOD INTC MSTR PLTR GOOGL META NVDA EWJ EWY AAPL AVGO BABA MSFT MU QQQ SNDK SPY TSM AMD
ARM BE BRKB CBRS COHR CRWV CSCO DIS FLNC HD JPM LITE MRVL NBIS ORCL QCOM QNTX RKLB SOXL UBER USAR V WDC WMT AAOI ADBE ALAB
AMAT ASML ASTS AXTI BMNR BX CIEN COST CRDO CRM CRWD DELL DKNG EBAY EWT EWZ GLW GME HIMS HPE IBM IREN IWM KLAC KORU LLY LRCX
MVLL NFLX NOK NOW NVO ONDS RIVN SMCI SONY SQQQ TQQQ URNM UVXY XLE ZM APP BITO CAT FLEX GEV GS PANW PYPL SHAZ SMH SNOW SOFI
SOXS STRC TBT TER TMF TTWO TXN TZA VRT WEN XBI DJT GDX IONQ KO MARA MRK MRNA NET PDD RDDT SHOP TEM VST ACN AMC ANET APLD
CVNA DDOG GPRO GTLB HUT MDB MP NKE NVDL OKLO PATH RUM TEAM TSLL TWST UNH XOM ZS ABBV AKAM AMGN BAC CEG EQT IBKR MCD MELI
MSTU OXY PFE RDW SMR SNPS STM VKTX AMDL CCJ ETN FRHC IBIT IGV JNJ NIO SOXX EIDO EWZS KSTR INTW MUU SNXX SKUU SKDD STXX
SAMSUNG SAMSUNGEM HYUNDAI SKHYNIX SKHY LGELECTRONICS NAVER HANMI KODEX200 CSOPSAMSUNG2L CSOPSKHYNIX2L HK0625 HK0700 HK0992
HK1810 HK1888 XIAOMI MEITUAN KUAISHOU POPMART BYD GIGADEV ZHIPU MINIMAX TENCENT CXMT ANTHROPIC OPENAI SPCX USDBRL
XAU XAG XPT XPD COPPER CL BZ NATGAS""".split())

# move: +1 = after a rise, -1 = after a fall.  All of them sell short.
F = dict(name='原版F', move=1, thr=0.25, stop=2.0, hold=24)
NEW = [dict(name='新1:周末BTC跌时追空', move=-1, thr=0.15, stop=3.0, hold=8,
            when=lambda t, btc: t.weekday() >= 5 and btc < -0.02),
       dict(name='新2:涨15%宽止损72h', move=1, thr=0.15, stop=5.0, hold=72,
            when=lambda t, btc: t.weekday() < 5 and 8 <= t.hour < 12)]


MARKS, PUSHED, FAILED = {}, [], []  # for the timing line at the end of a scan


def get(path, **q):
    url = API + path + ('?' + urllib.parse.urlencode(q) if q else '')
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'f-scan/1.0', 'Accept-Encoding': 'gzip'}), timeout=30) as r:
                body = r.read()
                return json.loads(gzip.decompress(body) if r.headers.get('Content-Encoding') == 'gzip' else body)
        except Exception as e:
            FAILED.append('%s%s' % (type(e).__name__, getattr(e, 'code', '')))
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def bot_time(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc) + timedelta(hours=8)


def signal(bars, rule=F):
    """Signal on the last bar of `bars` [(open_time, open, high, low, close, quote_volume)], or None."""
    if len(bars) < 26 or bars[-1][0] - bars[-25][0] != 24 * HOUR:
        return None
    move = rule['move']
    gain = bars[-1][4] / bars[-25][4] - 1
    prev = bars[-2][4] / bars[-26][4] - 1
    if move * gain < rule['thr'] or move * prev >= rule['thr']:
        return None
    qv24 = sum(b[5] for b in bars[-24:])
    if qv24 < 10e6:
        return None
    tr = [max(b[2] - b[3], abs(b[2] - a[4]), abs(b[3] - a[4])) for a, b in zip(bars[-15:-1], bars[-14:])]
    atr = sum(tr) / 14
    ref = bars[-1][4]
    return dict(gain=gain, qv24=qv24, ref=ref, atr=atr, stop=ref + rule['stop'] * atr, entry_time=bars[-1][0] + HOUR)


def replay(bars, rule=F):
    """All positions one coin would have had over these closed bars, one at a time: [(signal, end_time or None)].
    Once the entry bar has closed, the signal also carries fill, stop, exit price and how it ended."""
    out, busy_until, hold = [], 0, rule['hold']
    for i in range(25, len(bars)):
        s = signal(bars[i - 25:i + 1], rule)
        if not s or s['entry_time'] < busy_until:
            continue
        if i + 1 < len(bars):
            s['fill'] = bars[i + 1][1]
            s['stop'] = s['fill'] + rule['stop'] * s['atr']
        end = None
        for b in bars[i + 1:]:
            if b[0] >= s['entry_time'] + hold * HOUR:
                end, s['exit'], s['how'] = b[0], b[1], '到点平仓'  # closed at that bar's open
                break
            if b[2] >= s['stop']:
                end, s['exit'], s['how'] = b[0] + 1, max(s['stop'], b[1]), '碰到止损'
                break
        out.append((s, end))
        busy_until = end if end is not None else float('inf')
    return out


def load_config():
    """KEY=VALUE lines from f_scan_config.txt become settings unless the environment already has them."""
    if os.path.exists(CONFIG):
        with open(CONFIG, encoding='utf-8-sig') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    if value.strip():
                        os.environ.setdefault(key.strip(), value.strip())


def emit(text):
    """Show on screen (there is none under pythonw) and keep in the log."""
    if sys.stdout:
        print(text)
    if os.path.exists(LOG) and os.path.getsize(LOG) > 2_000_000:
        os.replace(LOG, LOG + '.old')
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(text + '\n')


TG = 'https://api.telegram.org/bot%s/sendMessage'


def push(text, *names):
    """Send to the user's own Telegram chat, long texts in several messages. A failure is only noted in the log, without the address
    (it holds the bot token). names: whose signals these are; they go out only if PUSH_ALSO has one of the names."""
    if names and not set(names) & set(os.environ.get('PUSH_ALSO', '').replace('，', ',').replace(' ', '').split(',')):
        return False
    token, chat = os.environ.get('TELEGRAM_TOKEN'), os.environ.get('TELEGRAM_CHAT')
    if not (token and chat):
        return False
    parts = ['']
    for block in text.split('\n\n'):
        if parts[-1] and len(parts[-1]) + len(block) > 3500:
            parts.append('')
        parts[-1] += ('\n\n' if parts[-1] else '') + block
    for part in parts:
        data = urllib.parse.urlencode({'chat_id': chat, 'text': part}).encode()
        for attempt in range(3):
            try:
                urllib.request.urlopen(TG % token, data=data, timeout=30).read()
                break
            except Exception as e:
                why = '%s %s' % (type(e).__name__, getattr(e, 'code', ''))
                if attempt == 2 or getattr(e, 'code', 0) in (400, 401, 403, 404):  # wrong token or chat, or the bot was blocked
                    emit('Telegram 没推出去: ' + why.strip())
                    return False
                time.sleep(3)
    emit('已推送到 Telegram')
    PUSHED.append(time.time())
    return True


RECORD = os.path.join(HERE, 'f_record.csv')
FIELDS = ['规则', '进场时间(北京)', '币', '时段', '24h涨幅%', 'BTC24h%', '上市天数', '补充:避开BTC大跌', '补充:5笔以内', '进场价', '止损价', '平仓价', '方式',
          'R(扣手续费和滑点 未扣资金费)']


def genuine(s):
    """The scan sees only the last 8 days. Once an older position has slid out of that window, a signal it had blocked looks like
    a new trade. So a trade is booked only if the same replay() over the 20 days before it shows it too."""
    rule = next(r for r in [F] + NEW if r['name'] == s['rule'])
    rows = get('/fapi/v1/klines', symbol=s['symbol'], interval='1h', endTime=s['entry_time'], limit=499)
    bars = [(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7])) for r in rows]
    return any(x['entry_time'] == s['entry_time'] for x, _ in replay(bars, rule))


def record(closed):
    """Append finished trades not yet in the record file."""
    seen = set()
    if os.path.exists(RECORD):
        with open(RECORD, encoding='utf-8-sig') as f:
            seen = {(r['规则'], r['进场时间(北京)'], r['币']) for r in csv.DictReader(f)}
    rows = []
    for s in sorted(closed, key=lambda x: x['entry_time']):
        key = (s['rule'], bot_time(s['entry_time']).strftime('%Y-%m-%d %H:%M'), s['symbol'])
        if key in seen:
            continue
        try:
            if not genuine(s):
                continue
        except Exception:  # not checked this time: the next hour tries again
            continue
        risk = s['stop'] - s['fill']
        r = (s['fill'] - s['exit']) / risk - 0.001 * (s['fill'] + s['exit']) / risk - (0.001 * s['exit'] / risk if s['how'] == '碰到止损' else 0)
        rows.append(dict(zip(FIELDS, [key[0], key[1], key[2], '主力' if s['main'] else '非主力', round(100 * s['gain'], 1), round(100 * s['btc24'], 2),
                                      s['age'], '是' if s['btc_ok'] else '否', '是' if s['cap_ok'] else '否', s['fill'], round(s['stop'], 10),
                                      s['exit'], s['how'], round(r, 3)])))
    if rows:
        new_file = not os.path.exists(RECORD)
        try:
            with open(RECORD, 'a', newline='', encoding='utf-8-sig' if new_file else 'utf-8') as f:
                w = csv.DictWriter(f, FIELDS)
                if new_file:
                    w.writeheader()
                w.writerows(rows)
        except PermissionError:  # open in Excel, say: book them next hour, this hour's signals still come out
            emit('f_record.csv 正被别的程序打开, 这次没记上, 下个小时补记')
            return 0
    return len(rows)


def sizing(sig):
    """Position size from the account and the loss you accept at the stop.  Leverage is chosen so that the
    isolated-margin liquidation price stays at least 25% beyond the stop (maintenance margin taken as 1%)."""
    account, risk = os.environ.get('F_ACCOUNT'), os.environ.get('F_RISK')
    stop_d = sig['stop'] / sig['ref'] - 1
    lev = max(1, int(1 / (stop_d * 1.25 + 0.01)))
    if not (account and risk):
        return '杠杆上限 %d 倍(再高会在打到止损前先强平); 设置 F_ACCOUNT、F_RISK 后显示下单量' % lev
    loss = float(account) * float(risk) / 100
    notional = loss / (stop_d + 0.002)  # 0.2% for fees and slippage on both sides
    small = ''
    if notional < sig.get('min_notional', 5.0):
        small = ' | 低于该币最小下单额 %gU, 这单放弃(不要为凑金额加大风险)' % sig.get('min_notional', 5.0)
    return '下单价值 %.0fU | 杠杆≤%d倍 | 保证金约 %.1fU | 打到止损约亏 %.1fU%s' % (notional, lev, notional / lev, loss, small)


def describe(s, hold):
    t = bot_time(s['entry_time'])
    return '做空 %s [%s] 24h %+.0f%% | 进场 %s 开盘(参考 %g) | 止损 %g(+%.1f%%) | %s 平仓' % (
        s['symbol'], '主力' if s['main'] else '非主力(只记录)', 100 * s['gain'], t.strftime('%m-%d %H:%M'), s['ref'], s['stop'],
        100 * (s['stop'] / s['ref'] - 1), (t + timedelta(hours=hold)).strftime('%m-%d %H:%M'))


def main():
    load_config()
    now, clock = get('/fapi/v1/time')['serverTime'], time.monotonic()
    MARKS['skew'] = now / 1000 - time.time()
    info = get('/fapi/v1/exchangeInfo')['symbols']
    now += int(1000 * (time.monotonic() - clock))
    past = now % HOUR  # started around the hour: history first, then the newest bars again once the exchange has them complete
    wait = HOUR - past + COMPLETE if past > HOUR - 90_000 else COMPLETE - past
    until = time.monotonic() + wait / 1000
    coins = sorted(s['symbol'] for s in info if s.get('contractType') == 'PERPETUAL' and s.get('quoteAsset') == 'USDT'
                   and s.get('status') == 'TRADING' and s.get('underlyingType', 'COIN') == 'COIN' and s['symbol'][:-4] not in TRADFI)
    min_notional = {s['symbol']: float(f['notional']) for s in info for f in s.get('filters', []) if f.get('filterType') == 'MIN_NOTIONAL'}
    onboard = {s['symbol']: s.get('onboardDate') for s in info}

    def bars_of(sym, limit=499):
        rows = get('/fapi/v1/klines', symbol=sym, interval='1h', limit=limit)
        return sym, [(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7])) for r in rows]

    with ThreadPoolExecutor(24) as ex:
        full = dict(ex.map(bars_of, coins))
        MARKS['历史取完'] = time.time()
        if wait > 0:
            time.sleep(max(0.0, until - time.monotonic()))
            now = get('/fapi/v1/time')['serverTime']
            for sym, last in ex.map(lambda c: bars_of(c, 3), coins):
                if last:
                    full[sym] = [b for b in full[sym] if b[0] < last[0][0]] + last
            MARKS['最新行情'] = time.time()
    days20 = {}
    for sym, rows in full.items():
        bars = [b for b in rows if b[0] + HOUR <= now]
        days20[sym] = (bars, len(rows) - len(bars))
    book = {sym: bars[-(199 - running):] for sym, (bars, running) in days20.items()}  # F and 急涨版 keep their 199 bars
    this_hour = now - now % HOUR
    btc = {b[0]: b[4] for b in book.get('BTCUSDT', [])}

    def btc24(entry_time):
        a, z = btc.get(entry_time - HOUR), btc.get(entry_time - 25 * HOUR)
        return a / z - 1 if a and z else 0.0

    def positions(rule):
        out = []
        for sym, bars in book.items():
            for s, end in replay(bars, rule):
                t = bot_time(s['entry_time'])
                s.update(rule=rule['name'], symbol=sym, end=end, main=t.weekday() < 5 and 8 <= t.hour < 12, btc24=btc24(s['entry_time']),
                         age=int((s['entry_time'] - onboard[sym]) / 86_400_000) if onboard.get(sym) else '', min_notional=min_notional.get(sym, 5.0))
                s['btc_ok'] = s['btc24'] >= -0.02
                out.append(s)
        return out

    def cap(items, hold, counts):  # supplement (not part of any rule): at most 5 at once, in arrival order
        open_until = []
        for s in sorted(items, key=lambda x: (x['entry_time'], x['symbol'])):
            open_until = [e for e in open_until if e > s['entry_time']]
            s['cap_ok'] = not counts(s) or len(open_until) < 5
            if counts(s) and s['cap_ok']:
                open_until.append(s['end'] if s['end'] is not None else s['entry_time'] + hold * HOUR)

    def still_open(items, hold):
        return [s for s in items if s['end'] is None and now < s['entry_time'] + hold * HOUR]

    f = positions(F)
    cap(f, F['hold'], lambda s: s['main'])
    closed = [s for s in f if s['end'] is not None and 'fill' in s]
    still = still_open(f, F['hold'])
    open_all, open_main = len(still), sum(s['main'] for s in still)
    watch = []
    for rule in NEW:
        items = [s for s in positions(rule) if rule['when'](bot_time(s['entry_time']), s['btc24'])]
        cap(items, rule['hold'], lambda s: True)
        closed += [s for s in items if s['end'] is not None and 'fill' in s]
        watch += [(rule, s) for s in still_open(items, rule['hold']) if s['entry_time'] == this_hour]
    recorded = record(closed)

    lines, main_new = [], False
    for s in sorted([s for s in still if s['entry_time'] == this_hour], key=lambda x: -x['gain']):
        main_new |= s['main']
        lines.append('F' + describe(s, F['hold']))
        lines.append('   ' + sizing(s))
        notes = []
        if not s['btc_ok']:
            notes.append('BTC 24h %+.1f%%(2025年这种时候亏, 2026年没复现)' % (100 * s['btc24']))
        if not s['cap_ok']:
            notes.append('主力单已满 5 笔: 补充规则建议跳过')
        if s['age'] != '' and s['age'] < 60:
            notes.append('上市 %d 天的新币' % s['age'])
        if notes:
            lines.append('   补充提示(未经确认): ' + '; '.join(notes))
    head = '北京时间 %s | 扫描 %d 个币 | 按原版规则仍挂着的单 %d(主力 %d) | 新记账 %d 笔' % (
        bot_time(now).strftime('%m-%d %H:%M'), len(coins), open_all, open_main, recorded)
    account, risk = os.environ.get('F_ACCOUNT'), os.environ.get('F_RISK')
    if account and risk and open_main:
        head += ' | 主力单若全部打到止损约亏本金 %.0f%%' % (open_main * float(risk))
    text = '\n'.join([head] + (lines or ['这一小时没有原版新信号']))
    emit(text)
    if watch:
        emit('观察中的新规律(只记录, 不建议下):')
        for rule, s in watch:
            emit('   %s %s' % (rule['name'], describe(s, rule['hold'])))
    if lines and (main_new or os.environ.get('F_PUSH_ALL') == '1'):
        push(text, '原版F')
    return book, btc24, onboard, now, {sym: bars for sym, (bars, _) in days20.items()}


# ---------------------------------------------------------------- 急涨版: 模拟, 在原版 F 跑完之后单独算
FAST = dict(move=1, thr=0.30, stop=1.5)  # what signal() needs
FAST_JUMP, FAST_TAKE, FAST_HOLD, FAST_BTC, FAST_MOST = 0.06, 5, 24, -0.02, 5
FAST_FROM = datetime(2026, 12, 23, 17, tzinfo=timezone.utc).timestamp() * 1000  # 越南时间 12-24 零点: 更早的行情参与过挑规则
FAST_RECORD = os.path.join(HERE, '急涨版_记录.csv')
FAST_FIELDS = ['进场时间(越南)', '币', '24h涨幅%', '最后1小时涨%', 'BTC24h%', '上市天数', '同时5单以内', '进场价', '止损价', '止盈价',
               '平仓时间(越南)', '平仓价', '方式', '其中资金费R', 'R(手续费 滑点 资金费都扣)']


def vn(ms, form='%Y-%m-%d %H:%M'):
    return (bot_time(ms) - timedelta(hours=1)).strftime(form)


def fast_positions(bars, btc24):
    """One coin, one position at a time over all hours, as in the back-test: every +30% crossing with BTC not down over 2%
    keeps the coin busy until that position would have ended; session and last-hour rise are looked at afterwards."""
    out, busy = [], 0
    if len(bars) < 26:
        return out
    # The window holds 8 days. A position from before it could still block a signal at its start, so the first 72 hours are
    # not judged (unless the coin is newly listed and nothing is cut off). After more than 4 days switched off, trades are missed.
    sure = bars[0][0] + 72 * HOUR if len(bars) > 190 else 0
    for i in range(25, len(bars)):
        s = signal(bars[i - 25:i + 1], FAST)
        if not s or s['entry_time'] < busy or btc24(s['entry_time']) < FAST_BTC:
            continue
        fill, dist = bars[i + 1][1] if i + 1 < len(bars) else None, FAST['stop'] * s['atr']
        base = fill or s['ref']
        s.update(fill=fill, stop=base + dist, take=base - FAST_TAKE * dist, jump=bars[i][4] / bars[i - 1][4] - 1, btc24=btc24(s['entry_time']), end=None)
        for b in bars[i + 1:]:
            if b[0] >= s['entry_time'] + FAST_HOLD * HOUR:
                s.update(end=b[0], exit=b[1], how='到24小时')
            elif b[2] >= s['stop']:
                s.update(end=b[0] + 1, exit=max(s['stop'], b[1]), how='碰到止损')
            elif b[3] <= s['take']:
                s.update(end=b[0] + 1, exit=s['take'], how='碰到止盈')
            else:
                continue
            break
        busy = s['end'] or float('inf')
        if s['entry_time'] >= sure:
            out.append(s)
    return out


def fast_funding(s):
    """Funding the short received (+) or paid (-) while it was open, in R; None if the exchange did not answer."""
    last = s['end'] - s['end'] % HOUR
    if last <= s['entry_time']:
        return 0.0
    try:
        got = get('/fapi/v1/fundingRate', symbol=s['symbol'], startTime=s['entry_time'] + 60_001, endTime=last + 60_000, limit=1000)
    except Exception:
        return None
    return sum(float(x['fundingRate']) * float(x.get('markPrice') or s['fill']) for x in got) / (s['stop'] - s['fill'])


def fast_r(s, price):
    """Result in units of the loss at the stop, after fees and slippage (funding comes on top)."""
    risk = s['stop'] - s['fill']
    return (s['fill'] - price) / risk - 0.001 * (s['fill'] + price) / risk - (0.001 * price / risk if s.get('how') == '碰到止损' else 0)


def fast_save(done):
    """Append finished trades not yet in the file; returns (how many were new, all rows of the file)."""
    rows = []
    if os.path.exists(FAST_RECORD):
        with open(FAST_RECORD, encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
    seen, new = {(r[FAST_FIELDS[0]], r['币']) for r in rows}, []
    for s in done:
        if (vn(s['entry_time']), s['symbol']) in seen:
            continue
        fund = fast_funding(s)
        r = (fund or 0) + fast_r(s, s['exit'])
        new.append(dict(zip(FAST_FIELDS, [vn(s['entry_time']), s['symbol'], round(100 * s['gain'], 1), round(100 * s['jump'], 1), round(100 * s['btc24'], 2), s['age'],
                                          '是' if s['in5'] else '否', s['fill'], round(s['stop'], 10), round(s['take'], 10) if s['take'] > 0 else '',
                                          vn(s['end']), round(s['exit'], 10), s['how'], '没取到' if fund is None else round(fund, 3), round(r, 3)])))
    if new:
        first = not rows
        try:
            with open(FAST_RECORD, 'w' if first else 'a', newline='', encoding='utf-8-sig' if first else 'utf-8') as f:
                w = csv.DictWriter(f, FAST_FIELDS)
                if first:
                    w.writeheader()
                w.writerows(new)
        except PermissionError:  # open in Excel, say: the next hour books them
            return None, rows + new
    return len(new), rows + new


def clock_ms(text, zone):
    return int(datetime.strptime(text, '%Y-%m-%d %H:%M').replace(tzinfo=timezone(timedelta(hours=zone))).timestamp() * 1000)


def paper(trades, now, share, cap=None):
    """A simulated account by the user's rules: PAPER_START on the set-up day and again on every 1 January (Vietnam time); a trade
    wins or loses a share of the balance it was opened with; PAPER_START is added when the balance is down by more than half from
    the year's high, or nearly gone; nothing is taken out. cap: largest position in U.
    trades: (entry, end or None, result in R, key, stop distance as a part of the price).
    Returns the balance, {key: amount lost at the stop}, how often money was added."""
    start, since = float(os.environ.get('PAPER_START') or 100), float(os.environ.get('PAPER_SINCE') or 0)
    bank = peak = start
    amount, adds, year, events = {}, 0, None, []
    for entry, end, r, key, away in trades:
        if entry >= since:
            events.append((entry, 1, key, away))
            if end is not None:
                events.append((max(end, entry + 1), 0, key, r))
    for t, what, key, x in sorted(events, key=lambda e: e[:2]) + [(now, 2, None, None)]:
        if vn(t, '%Y') != year:
            year, bank, peak, amount = vn(t, '%Y'), start, start, dict.fromkeys(amount, 0.0)
        if what == 1:
            if bank < 0.1 * start:
                bank, adds = bank + start, adds + 1
            amount[key] = share * bank if cap is None else min(share * bank, cap * x)
        elif what == 0:
            bank = max(bank + amount[key] * x, 0.0)
            peak = max(peak, bank)
            if bank < 0.5 * peak:
                bank, adds = bank + start, adds + 1
                peak = bank
    return bank, amount, adds


def f_trades():
    """Main-session trades of the original F for its own simulated account (a stop is taken as hit within the first hour)."""
    with open(RECORD, encoding='utf-8-sig') as f:
        rows = [r for r in csv.DictReader(f) if r['规则'] == F['name'] and r['时段'] == '主力']
    return [(e, e + (F['hold'] if r['方式'] == '到点平仓' else 1) * HOUR, float(r[FIELDS[-1]]), (e, r['币']), None) for r in rows for e in [clock_ms(r['进场时间(北京)'], 8)]]


def usd(v):
    return '%.1fU' % v if abs(v) < 100 else '%.0fU' % v


SHARES = 10, 15  # per cent of the balance lost at the stop; one simulated account for each


def deal(size, away, bank):
    """Position, margin at the leverage of the message, balance it was worked out from."""
    return '开仓 %s，保证金 %s（余额 %s）' % (usd(size), usd(size / leverage(away)), usd(bank))


def leverage(away):
    """The leverage of a message: the highest at which an isolated position is not liquidated before its stop, at most 20."""
    return min(20, max(1, int(1 / (away * 1.25 + 0.01))))


def zone(base, dist, side):
    """Between which prices an entry by hand still pays: a quarter of the stop distance towards the take profit, half of it towards
    the stop. Measured on one-minute bars of 2025 and 2026; entering up to 30 minutes later made no difference inside it."""
    return '%.5g – %.5g' % tuple(sorted((base + side * 0.25 * dist, base - side * 0.5 * dist)))


def fast_entry(s, amounts, late=0):
    """The Telegram text of a new signal: entry, stop, take profit and the amounts {10: loss at the stop, 15: ...}."""
    base = s['fill'] or s['ref']
    away = s['stop'] / base - 1
    return '\n'.join(['【急涨版】做空 %s' % s['symbol'],
                      '扫描价：%.6g（越南时间 %s%s）' % (base, vn(s['entry_time'], '%H:%M'), '，已经晚了 %d 分钟' % late if late > 10 else ''),
                      '入场区间：%s' % zone(base, s['stop'] - base, -1),
                      '止损：%.6g（+%.1f%%）' % (s['stop'], 100 * away),
                      '止盈：%.6g（-%.1f%%）' % (s['take'], 100 * (1 - s['take'] / base)) if s['take'] > 0 else '止盈：不设',
                      '杠杆：逐仓 %d 倍' % leverage(away), '金额（只选一行）：', *('　押%d%%：%s' % (k, deal(a / away, away, 100 * a / k)) for k, a in amounts.items()),
                      '最晚：%s 平仓' % vn(s['entry_time'] + FAST_HOLD * HOUR, '%m-%d %H:%M'),
                      '24小时 %+.0f%%，最后1小时 %+.0f%%' % (100 * s['gain'], 100 * s['jump'])])


def fast_tell(picked, rows, book, now, this_hour):
    """All messages of this hour: positions that ended, the balances, new signals."""
    booked = {}
    for r in rows:
        if r['同时5单以内'] == '是':
            end = clock_ms(r['平仓时间(越南)'], 7)
            booked[r['进场时间(越南)'], r['币']] = clock_ms(r['进场时间(越南)'], 7), end if r['方式'] == '到24小时' else end + HOUR - 1, float(r[FAST_FIELDS[-1]])
    trades, ended, fresh = [(*v, k, None) for k, v in booked.items()], [], []
    for s in picked:
        key = vn(s['entry_time']), s['symbol']
        if not s['in5']:
            continue
        if key in booked:
            if s['how'] != '到24小时' and s['end'] - s['end'] % HOUR == this_hour - HOUR:  # hit during the last hour
                ended.append((key, s['how'] + '，已经平仓', s['fill'], s['exit'], booked[key][2], ''))
        elif s['end'] is None and s['fill'] and s['entry_time'] + FAST_HOLD * HOUR == this_hour:  # the 24 hours are over right now
            price = book[s['symbol']][-1][4]
            trades.append((s['entry_time'], this_hour, fast_r(s, price), key, None))
            ended.append((key, '到24小时了，按规则现在平仓', s['fill'], price, fast_r(s, price), '约'))
        elif s['end'] is None and now < s['entry_time'] + FAST_HOLD * HOUR:
            trades.append((s['entry_time'], None, None, key, None))
            if s['entry_time'] == this_hour:
                fresh.append((key, s))
    books, texts = {k: paper(trades, now, k / 100) for k in SHARES}, []
    for key, what, a, b, r, about in ended:
        won = '，'.join('押%d%% %s%s' % (k, '+' if r > 0 else '', usd(books[k][1].get(key, 0) * r)) for k in SHARES)
        texts.append('【急涨版】%s %s\n入场 %.6g → 出场%s %.6g\n%s' % (key[1], what, a, about, b, won))
        emit('   ' + texts[-1].replace('\n', ' | '))
    if ended:
        shut, lines = {x[0] for x in ended}, []
        for k in SHARES:
            was = paper([(e, None if key in shut else x, r, key, d) for e, x, r, key, d in trades], now, k / 100)
            lines.append('急涨版 押%d%%：%s → %s%s' % (k, usd(was[0]), usd(books[k][0]), '（跌过一半，补了仓）' if books[k][2] > was[2] else ''))
        texts.append('模拟余额\n' + '\n'.join(lines))
    texts += [fast_entry(s, {k: books[k][1][key] for k in SHARES}, (now - this_hour) // 60_000) for key, s in fresh if key in books[10][1]]
    if texts:
        push('\n\n'.join(texts), '急涨版')


def fast_main(book, btc24, onboard, now):
    this_hour, picked = now - now % HOUR, []
    for sym, bars in book.items():
        for s in fast_positions(bars, btc24):
            t = bot_time(s['entry_time'])
            session = 8 <= t.hour < 12 if t.weekday() < 5 else 14 <= t.hour < 18
            if session and s['jump'] >= FAST_JUMP and s['entry_time'] >= FAST_FROM:
                s.update(symbol=sym, age=int((s['entry_time'] - onboard[sym]) / 86_400_000) if onboard.get(sym) else '')
                picked.append(s)
    picked.sort(key=lambda s: (s['entry_time'], -s['jump'], s['symbol']))  # in one hour the fastest riser goes first
    open_until = []
    for s in picked:
        open_until = [e for e in open_until if e > s['entry_time']]
        s['in5'] = len(open_until) < FAST_MOST
        if s['in5']:
            open_until.append(s['end'] or s['entry_time'] + FAST_HOLD * HOUR)
    count, rows = fast_save([s for s in picked if s['end'] and s['fill']])
    taken = [float(r[FAST_FIELDS[-1]]) for r in rows if r['同时5单以内'] == '是']
    saved = ('记录文件正被别的程序打开, 下个小时补记' if count is None else '新记账 %d 笔' % count) + ' | 12-24 起已平 %d 单, 合计 %+.1fR' % (len(taken), sum(taken))
    held = sum(1 for s in picked if s['in5'] and not s['end'] and now < s['entry_time'] + FAST_HOLD * HOUR)
    fresh = [s for s in picked if s['entry_time'] == this_hour]
    emit('急涨版(模拟) | 挂着 %d 单 | %s%s' % (held, saved, '' if fresh else ' | 这一小时没有新信号'))
    for s in fresh:
        emit('   急涨版做空 %s | 24h %+.0f%% 最后1小时 %+.0f%% | 越南时间 %s 开盘进(参考 %g) | 止损 %g(+%.1f%%) | 止盈 %s | 最晚 %s 平%s' % (
            s['symbol'], 100 * s['gain'], 100 * s['jump'], vn(s['entry_time'], '%m-%d %H:%M'), s['ref'], s['stop'], 100 * (s['stop'] / (s['fill'] or s['ref']) - 1),
            '%g(-%.1f%%)' % (s['take'], 100 * (1 - s['take'] / (s['fill'] or s['ref']))) if s['take'] > 0 else '无', vn(s['entry_time'] + FAST_HOLD * HOUR, '%m-%d %H:%M'),
            '' if s['in5'] else ' | 已满 5 单, 按规则不做'))
    fast_tell(picked, rows, book, now, this_hour)


if __name__ == '__main__':
    if sys.stdout:
        sys.stdout.reconfigure(encoding='utf-8')
    load_config()
    if os.environ.get('PAPER_START'):
        try:  # the original F's own sizing() then shows amounts that follow the balance
            os.environ.update(F_ACCOUNT='%.2f' % paper(f_trades(), time.time() * 1000, 0.10)[0], F_RISK='10')
        except Exception:
            pass
    try:
        market = main()
        MARKS['原版F'] = time.time()
    except Exception as e:
        # keep the error readable, without the request address (it could contain the bot token)
        emit('%s 运行出错: %s: %s' % (datetime.now().strftime('%m-%d %H:%M'), type(e).__name__, getattr(e, 'reason', '') or getattr(e, 'code', '')))
        sys.exit(1)
    try:  # weekday F gets its own message; the original F has already finished and written its lines
        sys.path.insert(0, HERE)
        import f_weekday
        f_weekday.run(SimpleNamespace(**globals()), market[0], market[3])
        MARKS['工作日F'] = time.time()
    except Exception as e:
        emit('工作日F出错(原版F不受影响): %s: %s' % (type(e).__name__, e))
    try:
        fast_main(*market[:4])
        MARKS['急涨版'] = time.time()
    except Exception as e:  # the original F has already finished and written its lines
        emit('急涨版出错(原版F不受影响): %s: %s' % (type(e).__name__, e))
    try:
        sys.path.insert(0, HERE)
        import scan_plans
        scan_plans.run(SimpleNamespace(**globals()), market[4], market[3])
        MARKS['方案B'] = time.time()
    except Exception as e:
        emit('方案B/超过B出错(不影响原版F和急涨版): %s: %s' % (type(e).__name__, e))
    at = lambda t: datetime.fromtimestamp(t + MARKS.get('skew', 0), timezone.utc).strftime('%M:%S.%f')[:-5]
    emit('计时(分:秒) ' + ' | '.join('%s %s' % (k, at(v)) for k, v in MARKS.items() if k != 'skew') + ' | 推送发出 %s | 接口出错 %d 次%s' % (
        ', '.join(at(t) for t in PUSHED) or '无', len(FAILED), (' (%s)' % ', '.join(sorted(set(FAILED)))) if FAILED else ''))
