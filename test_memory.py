import os, subprocess, tempfile, sys
from pathlib import Path
script = Path(__file__).parent / 'scripts/memory.py'
def call(args, fail=False):
    r = subprocess.run([sys.executable,'-X','utf8',script,*args.split('|')],capture_output=True,encoding='utf8')
    assert bool(r.returncode)==fail,(args,r)
    return r.stdout
with tempfile.TemporaryDirectory() as d:
    os.environ['TASK_MEMORY_HOME']=d
    root=Path(d)
    src=root/'demo'
    assert '没有进行中的任务' in call('pending')
    assert not list(root.iterdir())
    a=call('new|--name|demo').split()[1]
    b=call('join|T001|--role|核验').split()[1]
    def action(cmd,key,v,extra='',fail=False):
        return call(f'{cmd}|T001|--window|{key}|--version|{v}'+extra,fail)
    for key,v,value in [(a,2,'first'),(b,3,'verified'),(a,4,'second')]:
        src.write_text(value,encoding='utf8')
        action('update',key,v,'|--input|'+str(src))
    action('update',b,4,'|--input|'+str(src),True)
    s=call('show|T001')
    assert 'verified' in s and 'second' in s and 'first' not in s
    for cmd,key,v,phrase in [('finish',a,5,'确认结束 T001'),('drop',None,8,'确认放弃 T001')]:
        if key is None:
            call('restore|T001')
            key=call('join|T001').split()[1]
            action('leave',a,8,fail=True)
        extra='|--confirm|'+phrase
        action(cmd,key,v,extra,True)
        action(cmd,key,v)
        assert 'demo' in call('list')
        action(cmd,key,v,extra)
        assert not call('list')
        assert ('demo' in call('done'))==(cmd=='finish')
    assert src.exists() and 'demo' not in (root/'INDEX.md').read_text(encoding='utf8')
    assert 'T002' in call('new|--name|next')
    call('new|--name|小说')
    before = {p:p.stat().st_mtime_ns for p in root.rglob('*')}
    rows = call('pending').splitlines()
    assert [r.split('\t')[:2] for r in rows] == [['T002','next'],['T003','小说']]
    assert before == {p:p.stat().st_mtime_ns for p in root.rglob('*')}
    (root/'进行中/T003.md').rename(root/'已完成/T003.md')
    assert 'T003' not in call('pending')
    print('PASS')
