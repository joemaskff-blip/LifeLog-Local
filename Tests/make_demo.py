"""Create a simulated day for reviewing the offline export. No user logs."""
from pathlib import Path
import os,sys,tempfile,uuid,datetime
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'Core'))
import lifelog as L
day="2025-01-15"
def t(x):return L.parse_date(day+" "+x)[0]
def main():
    destination=Path(tempfile.mkdtemp(prefix='lifelog-demo-'))
    phone=destination/'Phone'
    phone.mkdir()
    def put(x,kind,app):
        stamp=L.local(t(x)).strftime(L.FORMAT)[:-3]
        f=phone/(kind+"_"+stamp+".txt")
        f.write_text(app if kind=='share' else f"{app} |{L.TITLE[kind]}|{day} {x}",encoding="utf-8")
        os.utime(f,(946684800,)*2)
    put('08:12:05.020','open','阅读')
    put('08:24:11.114','close','阅读')
    put('10:12:40.270','open','Safari')
    put('10:13:10.024','share','阅读笔记 · 关于注意力的文章\nhttps://example.org/reading')
    put('10:18:33.508','close','Safari')
    put('15:08:01.004','open','绘图')
    put('15:08:29.830','open','聊天')
    put('15:08:29.831','close','绘图')
    put('15:09:20.300','close','聊天')
    put('18:24:59.890','open','地图')
    def mac(x,kind,name,body=""):
        return dict(id=str(uuid.uuid4()),kind=kind,app=name,body=body,at=t(x))
    with tempfile.TemporaryDirectory() as folder,L.database(Path(folder)) as db:
        home=Path(folder)
        L.ingest(db,home,phone)
        L.maclog(db,[mac('10:08:44.000','open','浏览器'),mac('10:14:01.002','close','浏览器'),
            mac('15:01:05.251','open','文档'),mac('15:10:33.001','close','文档'),
            mac('15:10:33.001','open','LifeLog'),mac('15:10:41.502','note','随记','休息五分钟，记得回到刚才的阅读位置。'),
            mac('15:10:48.440','close','LifeLog'),mac('20:04:01.102','note','随记','想找一下上午读到的那篇文章。')])
        data=L.events(db,home,day)
        assert len(data)==18
        L.write_html(destination,day,data,L.sessions(db,day),demo=True)
    print(destination)
if __name__=='__main__':main()
