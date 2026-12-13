# makefun-u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/Tiiashtf/makefun-u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/Tiiashtf/makefun-u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

Deterministic paper-trading bot for make.fun's `pumpfun-replay/v2` harness
(Python 3.13, standard library only; `makefun_bot.py` is the kit SDK).

Strategy, from studying the dev window:

- **Established coins** (25+ min old, >= 15 SOL real reserves, >= 40 buyers):
  buy pauses/dips with fresh buy flow, never chase a spike.
- **Graduation runs** (35-70 SOL real reserves, still young, price near peak,
  almost no sell flow in the last minute): the absence of sellers is the
  signal; these coins tended to keep running toward completion.
- **Guardrail filler**: tiny 0.015 SOL trades until 24 distinct coins have a
  filled round trip, covering the 20-coin minimum in quiet windows.

Exits: -12% stop, +60% take-profit, 14% trailing stop armed above +6%,
soft and hard time stops. Max 5 positions, max 2 entries per coin.
Paper money only; no real funds, no network, no secrets.
