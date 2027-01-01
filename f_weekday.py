"""工作日 F: 原版 F 主力时段(越南时间周一到周五 7、8、9、10 点)的单。默认不推送, 只把模拟余额写进 f_scan.log; PUSH_ALSO 里有 工作日F 才推。
不下单, 不改原版 F 的规则和记录。
f_scan.py 在原版 F 跑完之后马上调用 run(); 出错不影响别的。金额按 F 自己的模拟账户算: 押 10% 和押 15% 各一个(规则和急涨版的账户一样)。
"""
HOUR = 3600_000


def r_of(s, price, stopped):
    """倍止损额: 扣手续费和滑点, 没扣资金费(和 f_record.csv 一样)"""
    risk = s['stop'] - s['fill']
    return (s['fill'] - price) / risk - 0.001 * (s['fill'] + price) / risk - (0.001 * price / risk if stopped else 0)


def positions(core, book, now):
    """主力时段的 F 单, 和原版 F 用同一个 replay()"""
    out, hold = [], core.F['hold'] * HOUR
    for sym, bars in book.items():
        for s, end in core.replay(bars, core.F):
            t = core.bot_time(s['entry_time'])
            if t.weekday() < 5 and 8 <= t.hour < 12:
                out.append(dict(s, symbol=sym, end=end, until=s['entry_time'] + hold))
    return sorted(out, key=lambda s: (s['entry_time'], -s['gain'], s['symbol']))


def entry_text(core, s, books, late):
    base = s.get('fill') or s['ref']
    away = s['stop'] / base - 1
    sums = ['　押%d%%：%s' % (k, core.deal(books[k][1][s['entry_time'], s['symbol']] / away, away, books[k][0])) for k in core.SHARES]
    return '\n'.join(['【工作日F】做空 %s' % s['symbol'],
                      '扫描价：%.6g（越南时间 %s%s）' % (base, core.vn(s['entry_time'], '%H:%M'), '，已经晚了 %d 分钟' % late if late > 10 else ''),
                      '入场区间：%s' % core.zone(base, s['stop'] - base, -1),
                      '止损：%.6g（+%.1f%%）' % (s['stop'], 100 * away),
                      '止盈：不设，拿满 24 小时',
                      '杠杆：逐仓 %d 倍' % core.leverage(away), '金额（只选一行）：', *sums,
                      '最晚：%s 平仓' % core.vn(s['until'], '%m-%d %H:%M'),
                      '24小时 %+.0f%%' % (100 * s['gain']),
                      '方案B、超过B 也推这个币的话是同一单，别重复下'])


def run(core, book, now):
    this_hour = now - now % HOUR
    mine = positions(core, book, now)
    trades = {k: (e, x, r, k, None) for e, x, r, k, _ in core.f_trades()}                                   # 已经记进 f_record.csv 的
    ended, fresh = [], []
    for s in mine:
        key = s['entry_time'], s['symbol']
        if s['end'] is not None and s.get('fill'):
            stopped = s['how'] == '碰到止损'
            hour = s['end'] - s['end'] % HOUR                                                               # 打到止损的那一根，或者满 24 小时的那一根
            r = trades[key][2] if key in trades else r_of(s, s['exit'], stopped)
            if key in trades or hour >= this_hour - HOUR:                                                   # 没记上的旧单不管，和 f_record.csv 保持一致
                trades[key] = s['entry_time'], hour + HOUR - 1 if stopped else hour, r, key, None
            if stopped and hour == this_hour - HOUR:
                ended.append((key, s, s['exit'], r, '碰到止损，已经平仓', ''))
        elif s['until'] == this_hour and s.get('fill'):                                                     # 刚好满 24 小时，准确的价下个小时才有
            price = book[s['symbol']][-1][4]
            r = r_of(s, price, False)
            trades[key] = s['entry_time'], this_hour, r, key, None
            ended.append((key, s, price, r, '到24小时了，按规则现在平仓', '约'))
        elif s['end'] is None and now < s['until']:
            trades[key] = s['entry_time'], None, None, key, None
            if s['entry_time'] == this_hour:
                fresh.append(s)
    rows = list(trades.values())
    books, texts = {k: core.paper(rows, now, k / 100) for k in core.SHARES}, []
    for key, s, price, r, what, about in ended:
        won = '，'.join('押%d%% %s%s' % (k, '+' if r > 0 else '', core.usd(books[k][1].get(key, 0) * r)) for k in core.SHARES)
        texts.append('【工作日F】%s %s\n入场 %.6g → 出场%s %.6g\n%s' % (s['symbol'], what, s['fill'], about, price, won))
    if ended:
        shut, lines = {x[0] for x in ended}, []
        for k in core.SHARES:
            was = core.paper([(e, None if key in shut else x, r, key, d) for e, x, r, key, d in rows], now, k / 100)
            lines.append('工作日F 押%d%%：%s → %s%s' % (k, core.usd(was[0]), core.usd(books[k][0]), '（跌过一半，补了仓）' if books[k][2] > was[2] else ''))
        texts.append('模拟余额\n' + '\n'.join(lines))
    texts += [entry_text(core, s, books, (now - this_hour) // 60_000) for s in fresh]
    core.emit('工作日F(模拟) | 挂着 %d 单 | 这一小时新信号 %d 个, 平仓 %d 个 | 模拟余额 %s' % (
        sum(s['end'] is None and now < s['until'] for s in mine), len(fresh), len(ended), '，'.join('押%d%% %s' % (k, core.usd(books[k][0])) for k in core.SHARES)))
    if texts:
        core.push('\n\n'.join(texts), '工作日F')
    return texts
