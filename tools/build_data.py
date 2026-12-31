"""Rebuild encrypted data.json for each parent page from an exported ledger DB.
usage: python3 build_data.py <db_dir> <repo_dir>
<db_dir> holds students/*.json and sessions/*.json (ArtifactData out_dir export).
Only students whose doc has pub.path and pub.key are built. Keys never leave the DB export.
A page is rewritten only when its decrypted content (ignoring generatedAt) changed."""
import json, glob, os, re, sys, base64, datetime
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEEP = ['date','no','kind','hwRate','hwMemo','pretest','tests','progress','hw','note']
EXAM = ['title','official','raw','std','pct','cut','grade','read','lit','sel','wrong']

FEE = re.compile(r'수업료|원\s*[x×*]|입금|계좌|송금|\d{2,3},\d{3}원')

def clean(note):
    out = []
    for line in str(note or '').split('\n'):
        if re.search(r'상품권|공약', line): break
        if FEE.search(line): continue
        out.append(line)
    return '\n'.join(out).strip()

def mock_note(n):
    """성적표 내부 메모는 숨기고, 추정·환산이라는 사실만 짧게 남긴다."""
    if not str(n or '').startswith('성적통지표 확정'): return n
    return '성적통지표 기준 · 원점수는 가채점 기준 추정' + (' · 등급·백분위는 환산값' if '환산' in n else '')

def empty(r):
    return not any([r.get('progress'), r.get('note'), r.get('hw'), r.get('tests'), r.get('pretest'), r.get('exam'), r.get('hwRate') is not None])

def load(path):
    x = json.load(open(path))
    return x.get('data', x) if isinstance(x.get('data'), dict) and 'sid' not in x else x

def next_of(sid, st, sessions, today):
    """다음 수업: 수업 중인 학생만. 기록해 둔 앞날 수업이 먼저, 없으면 정기 요일에서 계산."""
    if st.get('active') is False: return None
    fut = sorted((x for x in sessions if x.get('sid') == sid and x.get('kind', 'lesson') in ('lesson', 'consult') and (x.get('date') or '') >= today and empty(x)), key=lambda x: (x['date'], x.get('start') or ''))
    if fut: return {'date': fut[0]['date'], 'time': fut[0].get('start') or None}
    d0 = datetime.date.fromisoformat(today); off = st.get('plan') or {}; busy = {x.get('date') for x in sessions if x.get('sid') == sid}
    for i in range(35):
        d = d0 + datetime.timedelta(days=i); k = d.isoformat()
        if k in busy or (off.get(k) or {}).get('off'): continue
        for sl in sorted(st.get('slots') or [], key=lambda z: z.get('time') or ''):
            if sl.get('dow') == (d.weekday() + 1) % 7: return {'date': k, 'time': sl.get('time')}
    return None

def load_reports(db, sid, pub, repo):
    """share가 켜진 상담 리포트만. reports 내보내기가 없으면 이미 올라간 것을 그대로 둔다."""
    d = os.path.join(db, 'reports')
    if not os.path.isdir(d):
        try:
            E = json.load(open(os.path.join(repo, pub['path'], 'data.json')))
            return json.loads(AESGCM(key_of(pub['key'])).decrypt(base64.b64decode(E['iv']), base64.b64decode(E['ct']), None)).get('reports') or []
        except Exception: return []
    L = [json.load(open(f)) for f in glob.glob(os.path.join(d, '*.json'))]
    L = [{"date": x.get('date'), "title": x.get('title'), "text": x.get('text')} for x in L if x.get('sid') == sid and x.get('share') is True and x.get('text')]
    return sorted(L, key=lambda x: (x['date'] or '', x['title'] or ''), reverse=True)

def key_of(k): return base64.urlsafe_b64decode(k + '=' * (-len(k) % 4))

def main(db, repo):
    today = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9)).date().isoformat()
    sessions = [load(f) for f in glob.glob(os.path.join(db, 'sessions', '*.json'))]
    changed = []
    for f in glob.glob(os.path.join(db, 'students', '*.json')):
        sid = os.path.splitext(os.path.basename(f))[0]
        st = load(f); pub = st.get('pub') or {}
        if not (pub.get('path') and pub.get('key')): continue
        S = []
        for x in sessions:
            if x.get('sid') != sid or x.get('kind') in ('absent', 'event'): continue
            r = {k: x.get(k) for k in KEEP}; r['note'] = clean(r['note'])
            e = x.get('exam'); r['exam'] = {k: e.get(k) for k in EXAM} if e else None  # 자동 추정값(auto)도 그대로 학부모 페이지에 싣는다 (사용자 지시)
            if r.get('kind', 'lesson') == 'lesson' and empty(r): continue
            S.append(r)
        S.sort(key=lambda r: (r.get('date') or '', r.get('no') if isinstance(r.get('no'), (int, float)) else -1))
        cur = [x.get('no') for x in sessions if x.get('sid') == sid and isinstance(x.get('no'), (int, float)) and (x.get('date') or '9') <= today
               and x.get('kind') != 'event' and not (x.get('kind', 'lesson') == 'lesson' and empty(x))]
        body = {"reports": load_reports(db, sid, pub, repo), "next": next_of(sid, st, sessions, today), "curNo": max(cur) if cur else None, "teacher": "김용준", "student": {"display": pub.get('display') or st.get('name'), "elective": st.get('elective'), "unit": st.get('unit') or '차시'}, "sessions": S, "ksim": (st.get("ksim") if isinstance(st.get("ksim"), dict) and st["ksim"].get("show") is not False else None), "sims": [{"label": x.get("label"), "date": x.get("date"), "fit": x.get("fit"), "reach": x.get("reach"), "fitTotal": x.get("fitTotal"), "reachTotal": x.get("reachTotal"), "fit0": x.get("fit0"), "reach0": x.get("reach0"), "memo": x.get("memo"), "nb": x.get("nb"), "nb0": x.get("nb0"), "fitTop": x.get("fitTop"), "fitTop0": x.get("fitTop0")} for x in (st.get("sims") or []) if x.get("show") is not False], "univ": ({k: st["univ"].get(k) for k in ("source","date","basis","input","fit","reach","fitTotal","reachTotal","nubaek")} if isinstance(st.get("univ"), dict) else None), "mocks": [{"label": m.get("label"), "date": m.get("date"), "note": mock_note(m.get("note")), "items": m.get("items") or {}} for m in (st.get("mocks") or [])], "farewell": ({"title": st["farewell"].get("title"), "text": st["farewell"]["text"]} if isinstance(st.get("farewell"), dict) and st["farewell"].get("text") and st["farewell"].get("show") is not False else None), "advice": ({"text": st["advice"]["text"], "date": st["advice"].get("date")} if isinstance(st.get("advice"), dict) and st["advice"].get("text") and st["advice"].get("show") is not False else None)}
        key = key_of(pub['key']); out = os.path.join(repo, pub['path'], 'data.json')
        try:
            E = json.load(open(out))
            old = json.loads(AESGCM(key).decrypt(base64.b64decode(E['iv']), base64.b64decode(E['ct']), None))
            old.pop('generatedAt', None)
            old['sessions'].sort(key=lambda r: (r.get('date') or '', r.get('no') if isinstance(r.get('no'), (int, float)) else -1))
            if E.get("sv") == 10 and json.dumps(old, sort_keys=True, ensure_ascii=False) == json.dumps(body, sort_keys=True, ensure_ascii=False): continue
        except Exception: pass
        D = {"generatedAt": today, **body}
        iv = os.urandom(12); ct = AESGCM(key).encrypt(iv, json.dumps(D, ensure_ascii=False).encode(), None)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        json.dump({"v": 1, "sv": 10, "id": pub["path"], "iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(ct).decode()}, open(out, 'w'))
        changed.append(pub['path'])
    print("updated:", ", ".join(changed) if changed else "none")

if __name__ == '__main__': main(sys.argv[1], sys.argv[2])
