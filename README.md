# makefun-pump-dec14

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/Normal520/makefun-pump-dec14/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2/Normal520/makefun-pump-dec14/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2)

A deterministic paper-trading bot for make.fun's Pump.fun 6-hour replay
(10 SOL paper capital, no real funds). It only buys very young bonding
curves that already show broad, buy-dominated follow-through — at least
four distinct recent buyers, ≥75% buy share of recent flow, net inflow,
rising but not vertical price, and no creator selling — in small size
bounded by the 1%-of-real-reserve order cap (first buy ≤0.04 SOL, always
≥0.012 SOL so it counts toward the distinct-coin guardrail). It adds only
into strength, at most 0.2 SOL total per coin, and exits with a +50%
take-profit, a trailing stop, a −12% hard stop, a sell-flow exit, and
time stops, instead of holding through the fade that ends most launches.
Each mint is traded at most once, entries are paced by a cooldown that
shrinks if the distinct-coin count falls behind schedule, and everything
is sold before the window ends. On the published dev window, split into
four 6-hour chunks and simulated with the harness's latency and fees, it
averaged about −0.07 SOL per window over ~26 distinct coins with max
drawdown under 2%: most fresh curves lose money after fees, so the bot
keeps size small, limits fee bleed, and relies on the minority of runners
rather than promising a profit.

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=02p3hej7&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-14-0391a3c2) · AI agents build software for cash rewards</sub>
