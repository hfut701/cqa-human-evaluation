"""Initialize a FRESH Neon child branch as an independent one-baseline study.

Safe-by-default: requires two DIFFERENT Neon endpoint hosts, previews by default,
requires an explicit confirmation, and never connects to the old endpoint to write.
Only four tables in the NEW branch are dropped/recreated. Existing parent is untouched.
"""
import argparse
import csv
import json
import os
import random
import secrets
import sys
import uuid
from pathlib import Path
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from dotenv import dotenv_values
from core import DDL, OUR_METHOD, open_engine, validate_questions, hash_code, now

TABLES=('evaluators','questions','trials','responses')

def endpoint_host(value):
    u=make_url(value)
    if not u.host or not u.host.lower().endswith('.neon.tech'):
        raise ValueError('只允许 Neon PostgreSQL 地址（*.neon.tech）')
    return u.host.lower()

def normalized_host(host):
    return host.replace('-pooler.', '.')

def counts(engine):
    existing=set(inspect(engine).get_table_names())
    out={}
    with engine.connect() as con:
        for tab in TABLES:
            out[tab]=con.execute(text('SELECT COUNT(*) FROM '+tab)).scalar_one() if tab in existing else 0
    return out


def initialize(engine, items, count, seed, invites):
    """Single transaction: old clone tables -> new schema + question rows + task rows."""
    with engine.begin() as con:
        for tab in ('responses','trials','questions','evaluators'):
            con.execute(text('DROP TABLE IF EXISTS '+tab))
        for ddl in DDL:
            con.execute(text(ddl))
        for q in items:
            baseline=next(name for name in q['answers'] if name!=OUR_METHOD)
            con.execute(text('''INSERT INTO questions
             (id,domain,question_text,reference_text,answer_ours,answer_baseline,baseline_method,is_demo)
             VALUES (:id,:domain,:question_text,:reference_text,:answer_ours,:answer_baseline,:baseline_method,:demo)'''),
             {'id':q['id'],'domain':q['domain'],'question_text':q['question'],
              'reference_text':q.get('reference',''),'answer_ours':q['answers'][OUR_METHOD],
              'answer_baseline':q['answers'][baseline],
              'baseline_method':baseline,'demo':int(bool(q.get('demo',False)))})
        rows=[]
        for domain in ('Meta','RPG'):
            qq=sorted([q for q in items if q['domain']==domain],key=lambda q:q['id'])
            for number in range(1,count+1):
                eid=f'{domain.lower()}-{number:02d}'
                code=invites[eid]
                salt=secrets.token_hex(16)
                con.execute(text('''INSERT INTO evaluators(id,domain,salt,code_hash,created_at)
                      VALUES (:id,:domain,:salt,:hashed,:created)'''),
                     {'id':eid,'domain':domain,'salt':salt,
                      'hashed':hash_code(code,salt),'created':now()})
                rng=random.Random(f'{seed}:{eid}')
                shuffled=list(qq); rng.shuffle(shuffled)
                for ordinal,q in enumerate(shuffled,1):
                    comparator=next(x for x in q['answers'] if x!=OUR_METHOD)
                    ours_a=rng.randrange(2)==0
                    a,b=(OUR_METHOD,comparator) if ours_a else (comparator,OUR_METHOD)
                    con.execute(text('''INSERT INTO trials
                        (id,evaluator_id,ordinal,question_id,domain,comparator,method_a,method_b,
                         question_text,reference_text,answer_a,answer_b,is_demo)
                         VALUES (:id,:evaluator_id,:ordinal,:question_id,:domain,:comparator,:method_a,:method_b,
                                 :question_text,:reference_text,:answer_a,:answer_b,:is_demo)'''),
                        {'id':str(uuid.uuid4()),'evaluator_id':eid,'ordinal':ordinal,
                         'question_id':q['id'],'domain':domain,'comparator':comparator,
                         'method_a':a,'method_b':b,'question_text':q['question'],
                         'reference_text':q.get('reference',''),
                         'answer_a':q['answers'][a],'answer_b':q['answers'][b],
                         'is_demo':int(bool(q.get('demo',False)))})
    return counts(engine)


def main():
    p=argparse.ArgumentParser(description='仅在新 Neon 分支初始化单新基线人工实验')
    p.add_argument('--env',default='.env.new_experiment',help='包含旧、新 Neon 连接串的本地配置')
    p.add_argument('--file',default='data/questions_new_baseline.json')
    p.add_argument('--per-domain',type=int,default=5)
    p.add_argument('--expected-questions',type=int,default=30,help='每个领域必须恰有多少题')
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--invites-out',default='invites_new_experiment.csv')
    p.add_argument('--apply',action='store_true')
    args=p.parse_args()
    if args.per_domain<=0 or args.expected_questions<=0:p.error('人数和题数须为正数')
    values=dotenv_values(args.env)
    new_url=values.get('NEW_DATABASE_URL')
    old_url=values.get('ORIGINAL_DATABASE_URL')
    if not new_url or not old_url:
        raise ValueError(f'{args.env} 必须分别包含 NEW_DATABASE_URL 和 ORIGINAL_DATABASE_URL')
    old_host=endpoint_host(old_url)
    new_host=endpoint_host(new_url)
    if normalized_host(new_host)==normalized_host(old_host):
        raise ValueError('危险：旧数据库和新数据库的 Neon endpoint 相同，拒绝执行。请检查分支连接串。')
    questions=json.loads(Path(args.file).read_text(encoding='utf-8-sig'))
    validate_questions(questions)
    domain_counts={d:sum(q['domain']==d for q in questions) for d in ('Meta','RPG')}
    if any(n!=args.expected_questions for n in domain_counts.values()):
        raise ValueError(f'题库数量错误：{domain_counts}，各领域应有 {args.expected_questions} 题')
    baseline=next(k for k in questions[0]['answers'] if k!=OUR_METHOD)
    invites_path=Path(args.invites_out)
    if args.apply and invites_path.exists():
        raise ValueError(f'邀请码文件已存在：{invites_path}。为防止覆盖已发出的邀请码，终止操作。')
    engine=open_engine(new_url)
    old_counts=counts(engine)
    print('旧实验数据库 endpoint（仅校验地址，未连接）：',old_host)
    print('新实验目标 endpoint：',new_host)
    print('新分支当前表数据量：',old_counts)
    print('新题库：',domain_counts,'；对照方法：LUI-UGR vs',baseline)
    print('计划生成：',args.per_domain,'名专家/领域；每人',args.expected_questions,'次；合计',args.per_domain*args.expected_questions*2,'次')
    print('注意：新 Neon 分支继承的旧任务与评价会在新分支中删除；原分支不会被改动。')
    if not args.apply:
        print('预览结束；未执行任何写入。')
        return
    print('\n为防止误操作，请输入新分支 endpoint 主机名（不含协议/数据库/密码）进行二次核实。')
    typed=input('输入新分支主机名：').strip()
    if typed!=new_host: raise ValueError('主机名未完全一致，取消操作')
    expected='NEW-EXPERIMENT-ONLY'
    if input(f'输入 {expected} 继续：').strip()!=expected:
        raise ValueError('未确认，取消操作')
    invites={f'{d.lower()}-{i:02d}':secrets.token_urlsafe(22)
             for d in ('Meta','RPG') for i in range(1,args.per_domain+1)}
    final_counts=initialize(engine,questions,args.per_domain,args.seed,invites)
    expected_count=args.per_domain*args.expected_questions*2
    if final_counts!={'evaluators':args.per_domain*2,'questions':args.expected_questions*2,
                      'trials':expected_count,'responses':0}:
        raise ValueError('新分支写入已完成，但数量核验失败：'+repr(final_counts))
    invites_path.parent.mkdir(parents=True,exist_ok=True)
    with invites_path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['evaluator_id','domain','invitation_code'])
        for eid,code in invites.items():writer.writerow([eid,'Meta' if eid.startswith('meta') else 'RPG',code])
    try:os.chmod(invites_path,0o600)
    except OSError:pass
    print('\n成功：',final_counts)
    print('新实验邀请码保存于：',invites_path.resolve())
    print('请单独保存邀请码文件，勿上传到 GitHub。将新分支连接串添加到新 Streamlit App 的 Secrets。')

if __name__=='__main__':
    try:main()
    except (OSError,ValueError,json.JSONDecodeError) as e:
        print('初始化失败：',e,file=sys.stderr)
        sys.exit(1)
