"""How often would each candidate rule say GO, if luck did nothing (false alarm) or moved the rating by a known amount?"""
import random, statistics as st
random.seed(7)
def draw(mu,sd,n): return [min(10,max(0,round(random.gauss(mu,sd)))) for _ in range(n)]
def pairs(hi,lo): return sum((a>b)+.5*(a==b) for a in hi for b in lo)/(len(hi)*len(lo))
def case(shift,sd,mu):
    f1,f2,o=draw(mu,sd,5),draw(mu,sd,5),draw(mu-shift,sd,5)
    gap=st.mean(f1+f2)-st.mean(o); noise=abs(st.mean(f1)-st.mean(f2)); return gap,noise,pairs(f1+f2,o)
def case2(shift,sd,mu):
    f,o=draw(mu,sd,5),draw(mu-shift,sd,5); return st.mean(f)-st.mean(o),pairs(f,o)
rules={
 "gap>=1 & >=2x noise, 2 of 3": lambda c: sum(g>=1 and g>=2*n for g,n,_ in c)>=2,
 "gap>=1 & > noise,   2 of 3": lambda c: sum(g>=1 and g>n for g,n,_ in c)>=2,
 "pairs>=80%,         2 of 3": lambda c: sum(p>=.8 for *_,p in c)>=2,
 "gap>=.8 & >2x noise,2 of 3": lambda c: sum(g>=.8 and g>=2*n for g,n,_ in c)>=2,
}
N=6000
for sd in (.4,.8,1.2):
    print(f"\nspread of ratings sd={sd}   (share of tests that say GO in round 1)")
    print(f"{'rule':32s}"+"".join(f"shift {s:<5}" for s in (0,.5,1,1.5,2)))
    for name,r in rules.items():
        print(f"{name:32s}"+"".join(f"{sum(r([case(s,sd,random.uniform(4.5,6.5)) for _ in range(3)]) for _ in range(N))/N:<11.3f}" for s in (0,.5,1,1.5,2)))
    def both(s):
        k=0
        for _ in range(N):
            mus=[random.uniform(4.5,6.5) for _ in range(3)]
            a=[(lambda t:t[0]>=1 and t[0]>t[1])(case(s,sd,m)) for m in mus]
            b=[case2(s,sd,m)[0]>=1 for m in mus]
            k+= sum(x and y for x,y in zip(a,b))>=2
        return k/N
    print(f"{'rule 2, same 2 cases both rounds':32s}"+"".join(f"{both(s):<11.3f}" for s in (0,.5,1,1.5,2)))
