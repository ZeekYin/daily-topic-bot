"""恢复备份的顺手做法：关掉窗口（程序直接没了，留下 qun.db-wal），把备份里的 qun.db 拷回 data/ 盖上。看库还好不好。全是假数据"""
import os, sys, sqlite3, shutil, subprocess, tempfile
D=os.path.join(tempfile.gettempdir(),'daily-topic-bot-测试','数据','t11_恢复'); shutil.rmtree(D,ignore_errors=True); os.makedirs(D)
db=os.path.join(D,'qun.db'); bak=os.path.join(D,'备份.db')
child=r'''
import sqlite3, os, sys
db, bak = sys.argv[1], sys.argv[2]
c=sqlite3.connect(db, isolation_level=None); c.execute('pragma journal_mode=wal')
c.execute('create table msgs(id integer primary key, t text)'); c.execute('create index ti on msgs(t)')
c.execute('begin'); c.executemany('insert into msgs(t) values (?)', [('第%d条 '%i + 'x'*80,) for i in range(20000)]); c.execute('commit')
d=sqlite3.connect(bak); c.backup(d); d.close()                     # 早上 5 点备的那份（跟 store.backup 一样的办法）
c.execute('begin'); c.executemany('insert into msgs(t) values (?)', [('白天第%d条 '%i + 'y'*80,) for i in range(20000)]); c.execute('commit')
c.execute('pragma wal_checkpoint(truncate)')                       # 白天自己落过盘
c.execute('begin'); c.execute('delete from msgs where id % 3 = 0'); c.executemany('insert into msgs(t) values (?)', [('晚上第%d条 '%i + 'z'*80,) for i in range(5000)]); c.execute('commit')
os._exit(0)                                                        # 关掉窗口：程序直接没了，没收尾
'''
subprocess.run([sys.executable,'-I','-c',child,db,bak],check=True)
print('关掉以后 data 里：',sorted(f for f in os.listdir(D) if f.startswith('qun')),' qun.db-wal %.1f MB'%(os.path.getsize(db+'-wal')/2**20))
shutil.copy(bak, db)                                                # 只把 qun.db 拷回去
try:
    c=sqlite3.connect(db); print('拷回去以后 integrity_check：',[r[0][:70] for r in c.execute('pragma integrity_check').fetchall()[:2]]); print('条数：',c.execute('select count(*) from msgs').fetchone()[0],'（备份里是 20000）')
except Exception as e: print('打开就出错：',type(e).__name__,e)
