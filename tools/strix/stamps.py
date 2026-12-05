#!/usr/bin/env python3
import re, sys, collections
# usage: stamps.py RUN_LOG [skip_seconds]: per-pipeline GPU ms/frame averaged over the stamp windows.
def load(path, skip=90):
    win = []  # list of dicts
    cur = None; t0 = None; totals = []
    for l in open(path, errors='replace'):
        l = re.sub(r'\x1b\[[0-9;]*m', '', l)
        m = re.match(r'(\S+)Z .*the card.s time on dispatches per frame.*: the structure builder ([\d.]+) ms in \S+, programs that walk the structures ([\d.]+) ms in \S+, other dispatches ([\d.]+) ms in (\S+),', l)
        if m:
            ts = m.group(1)
            h, mi, s = ts.split('T')[1].split(':'); sec = int(h)*3600+int(mi)*60+float(s)
            if t0 is None: t0 = sec
            cur = {} if sec - t0 >= skip else None
            if cur is not None:
                win.append(cur); totals.append(float(m.group(2))+float(m.group(3))+float(m.group(4)))
            continue
        m = re.search(r'dispatches by their own stamps per frame: ([\d.]+) ms in ([\d.]+) \(.*?\) (.*)$', l)
        if m and cur is not None:
            cur[m.group(3).strip()] = (float(m.group(1)), float(m.group(2)))
    n = len(win)
    avg = collections.defaultdict(lambda: [0.0, 0.0])
    for w in win:
        for k, (ms, c) in w.items():
            avg[k][0] += ms / n; avg[k][1] += c / n
    return avg, sum(totals)/max(1,len(totals)), n
if __name__ == '__main__':
    a, tot, n = load(sys.argv[1])
    print(f"{n} windows, compute {tot:.2f} ms/frame")
    for k, (ms, c) in sorted(a.items(), key=lambda kv: -kv[1][0])[:30]:
        print(f"{ms:7.3f} ms {c:7.1f} {k}")
