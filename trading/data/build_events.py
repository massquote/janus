import csv, glob, os, sys, datetime as dt
from collections import Counter
S=sys.argv[1]; OUT=sys.argv[2]
D=dt.date; T=dt.timedelta
def nth_sun(y,m,n):  # n>=1 nth Sunday, n=-1 last Sunday
    if n>0:
        d=D(y,m,1); d+=T((6-d.weekday())%7); return d+T(7*(n-1))
    d=D(y,m+1,1)-T(1) if m<12 else D(y,12,31); return d-T((d.weekday()-6)%7)
def offset(zone, d):
    y=d.year
    if zone in ('NY','OTT'):
        return -4 if nth_sun(y,3,2)<=d<nth_sun(y,11,1) else -5
    if zone in ('LON','FRA','ZRH'):
        base=0 if zone=='LON' else 1
        return base+1 if nth_sun(y,3,-1)<=d<nth_sun(y,10,-1) else base
    if zone=='SYD':  # DST first Sun Oct -> first Sun Apr
        return 10 if nth_sun(y,4,1)<=d<nth_sun(y,10,1) else 11
    if zone=='WLG':  # DST last Sun Sep -> first Sun Apr
        return 12 if nth_sun(y,4,1)<=d<nth_sun(y,9,-1) else 13
    if zone=='TYO': return 9
    raise ValueError(zone)
def to_utc(datestr,timestr,zone):
    d=D.fromisoformat(datestr); h,m=map(int,timestr.split(':'))
    return dt.datetime(d.year,d.month,d.day,h,m)-T(hours=offset(zone,d))
rows=[]; END='2026-11-30'
def add(datestr,timestr,zone,cur,ev,src):
    if '2009-01-01'<=datestr<=END:
        rows.append((to_utc(datestr,timestr,zone).strftime('%Y-%m-%d %H:%M'),cur,ev,src))
# FOMC
press11={'2011-04-27','2011-06-22','2011-11-02','2012-01-25','2012-04-25','2012-06-20','2012-09-13','2012-12-12'}
for d in open(f'{S}/fomc_dates.txt').read().split():
    if d<'2013-03-20':
        if d in press11: t='12:30'; s='federalreserve.gov FOMC calendars; 12:30 ET statement on press-conference days per Fed release 2011-03-24'
        else: t='14:15'; s='federalreserve.gov FOMC calendars; 2:15pm ET statement (pre-2013-03-20 practice per Fed releases 2011-03-24/2013-03-13)'
    else: t='14:00'; s='federalreserve.gov FOMC calendars; 2:00pm ET per Fed release 2013-03-13 / statement header'
    add(d,t,'NY','USD','FOMC Rate Decision',s)
for f,ev,pre in (('nfp_files.txt','Nonfarm Payrolls (Employment Situation)','empsit'),('cpi_files.txt','CPI','cpi')):
    for x in open(f'{S}/{f}').read().split():
        d=f'{x[4:]}-{x[:2]}-{x[2:4]}'
        add(d,'08:30','NY','USD',ev,f'bls.gov news release archive ({pre}_{x}.htm); 8:30am ET')
# central banks from agent CSVs
Z={'ECB':('FRA','EUR'),'SNB':('ZRH','CHF'),'BoE':('LON','GBP'),'BoJ':('TYO','JPY'),'RBA':('SYD','AUD'),'BoC':('OTT','CAD'),'RBNZ':('WLG','NZD')}
for f in sorted(glob.glob(f'{S}/cb/*.csv')):
    for r in csv.DictReader(open(f,encoding='utf-8-sig')):
        r={k.strip():(v or '').strip() for k,v in r.items() if k}
        z,cur=Z[r['bank']]; src=r['source']
        if r.get('exact','yes').lower()!='yes' and not src.lower().startswith('approx'): src='APPROX TIME: '+src
        ev=r['event']; b=r['bank']; name=f'{b} Rate Decision'
        if b=='BoC' and 'MPR' in ev: name+=' (with MPR)'
        if b=='RBNZ' and 'Statement' in ev: name+=' (with MPS)'
        if 'unscheduled' in ev.lower() or (b=='SNB' and 'Assessment' not in ev): name+=' (unscheduled)'
        add(r['local_date'],r['local_time'],z,cur,name,src+' | orig: '+ev if b in ('BoJ','SNB') and 'Statement on Monetary Policy' not in ev and 'Assessment' not in ev else src)
rows=sorted(set(rows))
os.makedirs(os.path.dirname(os.path.abspath(OUT)),exist_ok=True)
with open(OUT,'w',newline='',encoding='utf-8') as fh:
    w=csv.writer(fh); w.writerow(['utc_datetime','currency','event','source']); w.writerows(rows)
c=Counter((r[1],r[2].split(' (')[0]) for r in rows)
for k in sorted(c): 
    ys=[r[0][:4] for r in rows if (r[1],r[2].split(' (')[0])==k]
    print(k,c[k],min(ys),max(ys))
print('total',len(rows))
