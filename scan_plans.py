"""方案B 和 超过B: 模拟扫描, 不下单。默认不推送, 只记录; PUSH_ALSO 里有 方案B 或 超过B 才推, 写一个就两个一起推。
f_scan.py 每小时在原版 F 和急涨版之后调用 run(), 出错不影响前面两个。
规则和战绩表里的一样(照着 2026 年的答案拼的, 2023 和 2025 年都亏)。时间窗口按北京时间写, 推送和记录用越南时间。
每个组合两个模拟账户: 押 10% 和押 15%。方案B 最多同时 8 单(押15%是6单), 超过B 最多 10 单(押15%是6单)、每单仓位最多 10 万U。
记录: 组合_记录.csv; 程序自己的记忆在 组合_状态.json, 不要改。
"""
import csv, json, os
from concurrent.futures import ThreadPoolExecutor

HOUR = 3600_000


def rule(say, move, win, thr, vol, side, stop, take, hold, day, hours, only):
    return dict(say=say, move=move, win=win, thr=thr, vol=vol, side=side, stop=stop, take=take, hold=hold, day=day, hours=hours, only=only)


# day: 0 weekdays, 1 weekends, 2 every day; hours: bot clock (Beijing), from-to; only: condition on BTC's last 24 hours or on funding
RULES = [rule('24小时涨30%后做空', 1, 24, .30, 10e6, -1, 1.5, 0, 24, 0, (8, 12), 'btc>=-2%'),
         rule('24小时涨30%后做空', 1, 24, .30, 10e6, -1, 1.5, 0, 24, 1, (14, 18), 'btc>=-2%'),
         rule('72小时跌25%后做多', -1, 72, .25, 3e6, 1, 3, 2, 48, 2, (21, 5), 'btc<=0'),
         rule('12小时跌10%后做空', -1, 12, .10, 3e6, -1, 1, 2, 12, 1, (0, 4), 'btc<=0'),
         rule('48小时跌20%后做多', -1, 48, .20, 3e6, 1, 4, 2, 96, 1, (8, 12), 'btc<=0'),
         rule('24小时涨25%后做空', 1, 24, .25, 10e6, -1, 2, 0, 24, 0, (8, 12), ''),
         rule('48小时跌10%后做多', -1, 48, .10, 3e6, 1, 2, 2, 12, 1, (14, 18), 'btc<=0'),
         rule('72小时跌15%后做空', -1, 72, .15, 3e6, -1, 1.5, 2, 12, 1, (21, 5), 'btc<=0'),
         rule('12小时跌20%后做多', -1, 12, .20, 3e6, 1, 3, 2, 96, 1, (8, 12), 'btc<=0'),
         rule('24小时涨25%后做多', 1, 24, .25, 30e6, 1, 1, 0, 96, 0, (21, 5), 'funding>=0'),
         rule('24小时跌15%后做多', -1, 24, .15, 3e6, 1, 4, 2, 24, 2, (8, 12), 'btc<=0'),
         rule('4小时跌10%后做多', -1, 4, .10, 3e6, 1, 6, 2, 96, 1, (4, 8), 'btc<=0')]
CAP = {'方案B': None, '超过B': 1e5}                                          # largest position in U
ACCOUNTS = {('方案B', 10): (9, 8), ('方案B', 15): (9, 6), ('超过B', 10): (12, 10), ('超过B', 15): (12, 6)}  # rules used, positions at once


def session(r, clock):
    a, b = r['hours']
    day = r['day'] == 2 or (clock.weekday() >= 5) == (r['day'] == 1)
    return day and (a <= clock.hour < b if a < b else clock.hour >= a or clock.hour < b)


def exit_of(side, fill, stop, take, until, bars, causal=True):
    """(end, price, how) of a position over the bars from its entry on, or None while it is open. When stop and take profit fall in
    one hour the stop counts. causal: a stop or take profit is known only when its hour is over."""
    for b in bars:
        if b[0] >= until:
            return b[0], b[1], '到时间'
        if (b[2] >= stop) if side < 0 else (b[3] <= stop):
            return b[0] + (HOUR - 1 if causal else 1), max(stop, b[1]) if side < 0 else min(stop, b[1]), '碰到止损'
        if take is not None and ((b[3] <= take) if side < 0 else (b[2] >= take)):
            return b[0] + (HOUR - 1 if causal else 0), take, '碰到止盈'
    return None


def positions(sym, bars, rules, btc24, funding, causal=True):
    """Every position the rules would have had in one coin, one at a time per rule over all hours (as in the back-test); the session
    is looked at afterwards.  Yields (rule number, position)."""
    n = len(bars)
    c = [b[4] for b in bars]
    gains, first = {}, {}
    for k, r in rules:
        W, key = r['win'], (r['move'], r['win'], r['thr'])
        if n < W + 2:
            continue
        if W not in gains:
            gains[W] = [c[i] / c[i - W] - 1 for i in range(W, n)]
        if key not in first:
            m, lim, g = r['move'], r['thr'] - 1e-12, gains[W]
            first[key] = [i + W for i in range(len(g)) if m * g[i] >= lim and not (i and m * g[i - 1] >= lim)]
        busy = 0
        for i in first[key]:
            entry = bars[i][0] + HOUR
            if entry < busy or i < 14 or sum(b[5] for b in bars[max(0, i - 23):i + 1]) < r['vol']:
                continue
            if r['only'].startswith('btc'):
                x = btc24(entry)
                if x is None or not (x >= -0.02 if r['only'] == 'btc>=-2%' else x <= 0):
                    continue
            elif r['only']:
                x = funding(sym, entry)
                if x is None or x < 0:
                    continue
            atr = sum(max(b[2] - b[3], abs(b[2] - a[4]), abs(b[3] - a[4])) for a, b in zip(bars[i - 14:i], bars[i - 13:i + 1])) / 14
            if not atr > 0:
                continue
            fill = bars[i + 1][1] if i + 1 < n else None
            p = dict(sym=sym, entry=entry, until=entry + r['hold'] * HOUR, dist=r['stop'] * atr, ref=c[i], fill=fill, gain=gains[r['win']][i - r['win']])
            price(p, r)
            done = exit_of(r['side'], fill, p['stop'], p['take'], p['until'], bars[i + 1:], causal) if fill else None
            p['end'], p['exit'], p['how'] = done or (None, None, None)
            busy = float('inf') if not done else done[0] + (1 if causal else 0)
            yield k, p


def price(p, r):
    base = p['fill'] or p['ref']
    p['stop'] = base - r['side'] * p['dist']
    take = base + r['side'] * r['take'] * p['dist']
    p['take'] = take if r['take'] and take > 0 else None


def result(p, side, px, how):
    """Units of the loss at the stop, after fees and slippage, before funding."""
    return (side * (px - p['fill']) - 0.001 * (p['fill'] + px) - (0.001 * px if how == '碰到止损' else 0)) / p['dist']


def admit(new, known, account, causal=True):
    """Which of the new positions an account takes: only its rules, one per coin, at most so many at once, in order of time."""
    rules, most = ACCOUNTS[account]
    span = lambda p: (p['entry'], max(p['end'] if p['end'] is not None else p['until'], p['entry'] + 1), p['sym'])
    held = [span(p) for p in known if account in p['acc']]
    for p in new:
        if p['n'] < rules:
            open_ = [h for h in held if h[0] <= p['entry'] < h[1]]
            if len(open_) < most and all(h[2] != p['sym'] for h in open_):
                p['acc'].append(account)
                held.append(span(p))


# ---------------------------------------------------------------- once an hour

def load(path):
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            state = json.load(f)
        for p in state['trades']:
            p['acc'] = [tuple(a) for a in p['acc']]
        return state
    return None


def save(path, state):
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def table(core, path, trades):
    """The user's file, written anew each time; skipped while it is open in another program."""
    head = ['进场时间(越南)', '币', '方向', '规则', '方案B押10%', '方案B押15%', '超过B押10%', '超过B押15%', '进场价', '止损价', '止盈价', '最晚平仓(越南)',
            '平仓时间(越南)', '平仓价', '方式', '其中资金费R', 'R(手续费 滑点 资金费都扣)']
    try:
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(head)
            for p in trades:
                w.writerow([core.vn(p['entry']), p['sym'], '做空' if RULES[p['n']]['side'] < 0 else '做多', RULES[p['n']]['say'], *('做' if a in p['acc'] else '' for a in ACCOUNTS),
                            p['fill'] or p['ref'], round(p['stop'], 10), round(p['take'], 10) if p['take'] else '', core.vn(p['until']),
                            core.vn(p['end']) if p['end'] else '', round(p['exit'], 10) if p['exit'] else '', p['how'] or '还挂着',
                            '' if p['r'] is None else round(p['fund'], 3), '' if p['r'] is None else round(p['r'], 3)])
    except PermissionError:
        pass


def merged(parts, form):
    """Lines for 方案B and 超过B: one line when both say the same.  parts: [(plan, text)], form: how plan and text are joined."""
    said = {}
    for plan, text in parts:
        said.setdefault(text, []).append(plan)
    return [form(plans, text, len(said) == 1) for text, plans in said.items()]


def names(accounts):
    return ' + '.join(v for v in CAP if any(a[0] == v for a in accounts))


def entry_text(core, p, books):
    """The Telegram text of a new signal. books: what paper() returned for each account."""
    r, base = RULES[p['n']], p['fill'] or p['ref']
    away = p['dist'] / base
    sums = []
    for pct in (10, 15):
        told = [(a[0], core.deal(books[a][1][id(p)] / away, away, books[a][0]) if a in p['acc'] and books[a][1].get(id(p)) else '位置满了，不做') for a in ACCOUNTS if a[1] == pct and p['n'] < ACCOUNTS[a][0]]
        sums += merged(told, lambda plans, text, alone: '　%s押%d%%：%s' % ('' if alone else ' + '.join(plans) + ' ', pct, text))
    return '\n'.join(['【%s】%s %s' % (names(p['acc']), '做空' if r['side'] < 0 else '做多', p['sym']),
                            '扫描价：%.6g（越南时间 %s）' % (base, core.vn(p['entry'], '%H:%M')),
                            '入场区间：%s' % core.zone(base, p['dist'], r['side']),
                            '止损：%.6g（%+.1f%%）' % (p['stop'], 100 * (p['stop'] / base - 1)),
                            '止盈：%.6g（%+.1f%%）' % (p['take'], 100 * (p['take'] / base - 1)) if p['take'] else '止盈：不设',
                            '杠杆：逐仓 %d 倍' % core.leverage(away), '金额（只选一行）：', *sums, '最晚：%s 平仓' % core.vn(p['until'], '%m-%d %H:%M'), '规则：' + r['say']])


def run(core, book, now):
    """book: closed hourly bars of the last 20 days per coin; core: the functions and settings of f_scan.py."""
    this_hour, folder = now - now % HOUR, core.HERE
    btc = {b[0]: b[4] for b in book.get('BTCUSDT', [])}

    def btc24(entry):
        a, z = btc.get(entry - HOUR), btc.get(entry - 25 * HOUR)
        return a / z - 1 if a and z else None

    oldest, asked = this_hour - 9 * 24 * HOUR, set()
    paid = [(k, r) for k, r in enumerate(RULES) if r['only'].startswith('funding')]
    for sym, bars in book.items():  # a trial run that lets every crossing pass shows which coins have one
        for _, p in positions(sym, bars, paid, btc24, lambda s, e: 0.0 if e >= oldest else None):
            asked.add(sym)
            break

    def rate(sym):
        got = core.get('/fapi/v1/fundingRate', symbol=sym, startTime=oldest - 9 * HOUR, limit=1000)
        return sym, [(int(x['fundingTime']), float(x['fundingRate'])) for x in got]

    with ThreadPoolExecutor(16) as ex:
        rates = dict(ex.map(rate, sorted(asked)))

    def funding(sym, entry):  # the last funding rate known at the entry
        return next((r for t, r in reversed(rates.get(sym, [])) if t <= entry + 60_000), 0.0) if entry >= oldest else None

    path = os.path.join(folder, '组合_状态.json')
    state = load(path) or {'since': this_hour, 'trades': []}
    trades = state['trades']
    seen = {(p['n'], p['entry'], p['sym']) for p in trades}
    found = []
    for sym, bars in book.items():
        for n, p in positions(sym, bars, list(enumerate(RULES)), btc24, funding):
            if p['entry'] >= max(state['since'], this_hour - 10 * 24 * HOUR) and (n, p['entry'], sym) not in seen and session(RULES[n], core.bot_time(p['entry'])):
                found.append(dict(p, n=n, acc=[], r=None, fund=0.0, told=False))
    found.sort(key=lambda p: (p['entry'], p['sym'], p['n']))

    ended = []
    for p in trades + found:                                    # what has happened to the open ones
        side, bars = RULES[p['n']]['side'], book.get(p['sym'])
        if p['r'] is not None or not bars:
            continue
        after = [b for b in bars if b[0] >= p['entry']]
        if after and not p['fill']:
            p['fill'] = after[0][1]
            price(p, RULES[p['n']])
        done = exit_of(side, p['fill'], p['stop'], p['take'], p['until'], after) if after else None
        if done:
            p['end'], p['exit'], p['how'] = done
            last, fund = done[0] - done[0] % HOUR, 0.0
            if last > p['entry']:
                try:
                    due = core.get('/fapi/v1/fundingRate', symbol=p['sym'], startTime=p['entry'] + 60_001, endTime=last + 60_000, limit=1000)
                    fund = -side * sum(float(x['fundingRate']) * float(x.get('markPrice') or p['fill']) for x in due) / p['dist']
                except Exception:
                    pass
            p['fund'], p['r'] = fund, result(p, side, done[1], done[2]) + fund
            if not p['told'] and last == this_hour - HOUR and done[2] != '到时间':
                ended.append((p, p['exit'], p['r'], ''))
        elif p['until'] == this_hour and p['fill']:              # its time is up right now; the exact price is booked next hour
            px = bars[-1][4]
            ended.append((p, px, result(p, side, px, '到时间'), '约'))
        p['told'] = p['told'] or any(x[0] is p for x in ended)
    for account in ACCOUNTS:
        admit(found, trades, account)
    trades += [p for p in found if p['acc']]
    ended = [x for x in ended if x[0]['acc']]
    save(path, state)
    table(core, os.path.join(folder, '组合_记录.csv'), trades)

    now_r = {id(p): (this_hour, r) for p, _, r, about in ended if about}

    def account_book(account, but=()):
        rows = []
        for p in trades:
            if account in p['acc']:
                end, r = now_r.get(id(p), (p['end'], p['r']))
                rows.append((p['entry'], None if id(p) in but else end, r, id(p), p['dist'] / (p['fill'] or p['ref'])))
        return core.paper(rows, now, account[1] / 100, CAP[account[0]])

    books = {a: account_book(a) for a in ACCOUNTS}
    fresh = [p for p in trades if p['entry'] == this_hour and p['end'] is None]
    core.emit('方案B/超过B(模拟) | 挂着 %d 单 | 这一小时新信号 %d 个, 平仓 %d 个' % (sum(p['r'] is None and p['until'] > now for p in trades), len(fresh), len(ended)))
    texts = []
    for p, px, r, about in ended:
        lines = ['【%s】%s %s' % (names(p['acc']), p['sym'], '到时间了，按规则现在平仓' if about else p['how'] + '，已经平仓'), '入场 %.6g → 出场%s %.6g' % (p['fill'], about, px)]
        won = [(v, '，'.join('押%d%% %s%s' % (a[1], '+' if r > 0 else '', core.usd(books[a][1].get(id(p), 0) * r)) for a in p['acc'] if a[0] == v)) for v in CAP]
        lines += merged([x for x in won if x[1]], lambda plans, text, alone: text if alone else '%s：%s' % (' + '.join(plans), text))
        texts.append('\n'.join(lines))
    if ended:
        shut, lines = {id(x[0]) for x in ended}, []
        for pct in (10, 15):
            moved = []
            for a in ACCOUNTS:
                if a[1] == pct and any(a in x[0]['acc'] for x in ended):
                    was = account_book(a, shut)
                    moved.append((a[0], '%s → %s%s' % (core.usd(was[0]), core.usd(books[a][0]), '（跌过一半，补了仓）' if books[a][2] > was[2] else '')))
            lines += merged(moved, lambda plans, text, alone: '%s 押%d%%：%s' % (' + '.join(plans), pct, text))
        texts.append('模拟余额\n' + '\n'.join(lines))
    texts += [entry_text(core, p, books) for p in fresh]
    if texts:
        core.push('\n\n'.join(texts), '方案B', '超过B')
