"""Private local admin CLI (never commit .env or DATABASE_URL)."""
import argparse
import json
import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()
from core import (open_engine,init_db,import_questions,make_invites,assign_trials,
                  export_rows,make_report,csv_text,EXPORT_FIELDS,REPORT_FIELDS,snapshot)

def main():
    p=argparse.ArgumentParser(description='CQA human evaluation admin, local terminal only')
    p.add_argument('--db',help='Neon PostgreSQL connection URL; prefer DATABASE_URL environment variable')
    sub=p.add_subparsers(dest='cmd',required=True)
    imp=sub.add_parser('import-questions'); imp.add_argument('file')
    se=sub.add_parser('seed-evaluators');se.add_argument('--per-domain',type=int,default=5)
    assign=sub.add_parser('assign');assign.add_argument('--seed',type=int,default=42)
    export=sub.add_parser('export');export.add_argument('--out',default='raw_results.csv')
    report=sub.add_parser('report');report.add_argument('--out',default='summary_results.csv')
    snap=sub.add_parser('backup');snap.add_argument('--out',default='full_backup.json')
    args=p.parse_args()
    url=args.db or os.environ.get('DATABASE_URL') or 'sqlite:///local_development.sqlite3'
    print('数据库：','SQLite 本地测试' if url.startswith('sqlite:') else '远程 PostgreSQL（连接凭证不展示）')
    engine=open_engine(url);init_db(engine)
    if args.cmd=='import-questions':
        questions=json.loads(Path(args.file).read_text(encoding='utf-8-sig'))
        print('成功导入问题数：',import_questions(engine,questions))
    elif args.cmd=='seed-evaluators':
        created=make_invites(engine,per_domain=args.per_domain)
        if created:
            print('下面的邀请码只在创建时显示，请安全保存并分别发送给新实验的评价者：')
            for eid,code in created: print(eid,code)
        else: print('所有评价者已创建，原邀请码不可恢复。没有覆盖数据库。')
    elif args.cmd=='assign':
        for eid,(kind,count) in assign_trials(engine,args.seed).items():
            print(eid,kind,count)
    elif args.cmd=='export':
        output=Path(args.out);output.write_text(csv_text(export_rows(engine),EXPORT_FIELDS),encoding='utf-8')
        print('已导出：',output.resolve())
    elif args.cmd=='report':
        output=Path(args.out);output.write_text(csv_text(make_report(export_rows(engine)),REPORT_FIELDS),encoding='utf-8')
        print('已导出：',output.resolve())
    elif args.cmd=='backup':
        output=Path(args.out)
        if output.exists(): raise ValueError('备份文件已存在，请换用带日期的文件名')
        output.write_text(json.dumps(snapshot(engine),ensure_ascii=False,indent=2),encoding='utf-8')
        print('完整快照已备份：',output.resolve(), '。包含邀请码哈希，请安全保存。')

if __name__=='__main__':main()
