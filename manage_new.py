"""Read/export/report/backup only, always from the NEW Neon branch."""
import os
import sys
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

if len(sys.argv)<2 or sys.argv[1] not in ('export','report','backup'):
    raise SystemExit('只支持 export、report、backup，例如：python manage_new.py report --out exports/summary_new.csv')
config=dotenv_values('.env.new_experiment')
new=config.get('NEW_DATABASE_URL'); old=config.get('ORIGINAL_DATABASE_URL')
if not new or not old:
    raise SystemExit('缺少 .env.new_experiment 的新旧数据库连接配置')
def norm(x):
    return make_url(x).host.lower().replace('-pooler.','.')
if norm(new)==norm(old) or not norm(new).endswith('.neon.tech'):
    raise SystemExit('拒绝：新旧数据库不能是同一 Neon endpoint')
os.environ['DATABASE_URL']=new
from manage import main
main()
