import os, sqlite3, secrets, io, zipfile
from pathlib import Path
from functools import wraps
from xml.sax.saxutils import escape
from flask import Flask, g, session, request, redirect, url_for, render_template, flash, abort, send_file
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
base = Path(__file__).parent
app.config.update(DATABASE=os.getenv('STOCKFLOW_DB', str(base/'instance'/'stockflow.db')), SECRET_KEY=os.getenv('SECRET_KEY'), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', MAX_CONTENT_LENGTH=1024*1024)
Path(app.config['DATABASE']).parent.mkdir(parents=True, exist_ok=True)
if not app.config['SECRET_KEY']:
    key=Path(app.config['DATABASE']).parent/'.secret'
    if not key.exists():
        key.write_text(secrets.token_hex(32)); key.chmod(0o600)
    app.config['SECRET_KEY']=key.read_text()

def db():
    if 'db' not in g:
        g.db=sqlite3.connect(app.config['DATABASE'], timeout=10)
        g.db.row_factory=sqlite3.Row
        g.db.execute('PRAGMA foreign_keys=ON')
    return g.db

@app.teardown_appcontext
def close(_):
    if 'db' in g: g.db.close()

def init():
    c=db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT CHECK(role IN ('admin','staff')) NOT NULL DEFAULT 'staff', active INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, sku TEXT UNIQUE NOT NULL, name TEXT NOT NULL, category TEXT NOT NULL, supplier TEXT NOT NULL, price INTEGER CHECK(price>=0) NOT NULL, stock INTEGER CHECK(stock>=0) NOT NULL DEFAULT 0, minimum INTEGER CHECK(minimum>=0) NOT NULL DEFAULT 5, archived INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS movements(id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), user_id INTEGER NOT NULL REFERENCES users(id), delta INTEGER NOT NULL CHECK(delta!=0), note TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY);
    """)
    if c.execute("SELECT 1 FROM metadata WHERE key='seed'").fetchone(): return
    for name,email,pw,role in [('Администратор','admin@stockflow.local',os.getenv('ADMIN_PASSWORD','StockAdmin!2026'),'admin'),('Менеджер','staff@stockflow.local','StockStaff!2026','staff')]:
        c.execute('INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)',(name,email,generate_password_hash(pw),role))
    catalog={
    'Электроника': ['Ноутбук ASUS VivoBook','Монитор Samsung 24','Клавиатура Logitech','Мышь беспроводная','SSD Kingston 1TB','USB-C хаб','Наушники JBL','Веб-камера Full HD','Пауэрбанк 20000','Кабель HDMI','Роутер TP-Link','Флешка 64GB'],
    'Канцелярия':['Бумага A4 500 листов','Ручка синяя','Блокнот A5','Степлер','Папка-регистратор','Маркеры набор','Карандаш HB','Стикеры','Ножницы','Скотч'],
    'Бытовые товары':['Контейнер 2 л','Термос 500 мл','Кружка керамическая','Лампа настольная','Удлинитель','Батарейки AA','Полотенце','Салфетки','Дозатор мыла','Органайзер'],
    'Инструменты':['Отвёртки набор','Рулетка 5 м','Молоток','Плоскогубцы','Клеевой пистолет','Перчатки рабочие','Уровень','Фонарь LED','Ключ разводной','Набор бит'],
    'Офис':['Кресло офисное','Подставка для ноутбука','Доска магнитная','Корзина для бумаг','Калькулятор','Лоток для бумаг','Коврик для мыши','Часы настенные','Стойка для документов','Настольный вентилятор']}
    i=0
    for cat,names in catalog.items():
        for name in names:
            i+=1; qty=(i*13)%90 if i%7 else 2
            price=990+i*750 if cat!='Электроника' else 3500+i*8900
            cur=c.execute('INSERT INTO products(sku,name,category,supplier,price,stock,minimum) VALUES(?,?,?,?,?,?,?)',(f'SF-{i:04}',name,cat,['Astana Supply','QazTrade','Tech Market'][i%3],price,qty,8))
            if qty: c.execute('INSERT INTO movements(product_id,user_id,delta,note) VALUES(?,1,?,?)',(cur.lastrowid,qty,'Начальный остаток'))
    c.execute("INSERT INTO metadata VALUES('seed')"); c.commit()

@app.before_request
def identify():
    g.user=db().execute('SELECT * FROM users WHERE id=? AND active=1',(session.get('uid'),)).fetchone()
    if 'csrf' not in session: session['csrf']=secrets.token_hex(24)
    if request.method=='POST' and not secrets.compare_digest(request.form.get('csrf',''),session['csrf']): abort(400)

def access(admin=False):
    def deco(fn):
        @wraps(fn)
        def wrapped(*a,**kw):
            if not g.user: return redirect(url_for('login'))
            if admin and g.user['role']!='admin': abort(403)
            return fn(*a,**kw)
        return wrapped
    return deco

@app.route('/login',methods=['GET','POST'])
def login():
    if request.method=='POST':
        u=db().execute('SELECT * FROM users WHERE email=? AND active=1',(request.form.get('email','').strip().lower(),)).fetchone()
        if u and check_password_hash(u['password'],request.form.get('password','')):
            session.clear(); session['uid']=u['id']; session['csrf']=secrets.token_hex(24); return redirect('/')
        flash('Неверный email или пароль','error')
    return render_template('auth.html',register=False)

@app.route('/register',methods=['GET','POST'])
def register():
    if request.method=='POST':
        name=request.form.get('name','').strip(); email=request.form.get('email','').strip().lower(); pw=request.form.get('password','')
        if not name or '@' not in email or len(pw)<8: flash('Введите имя, email и пароль от 8 символов','error')
        else:
            try:
                db().execute('INSERT INTO users(name,email,password,active) VALUES(?,?,?,0)',(name,email,generate_password_hash(pw))); db().commit()
                flash('Аккаунт создан. Дождитесь активации администратором.','ok'); return redirect('/login')
            except sqlite3.IntegrityError: flash('Email уже используется','error')
    return render_template('auth.html',register=True)

@app.post('/logout')
def logout():
    session.clear(); return redirect('/login')

@app.get('/')
@access()
def dashboard():
    c=db(); stats=c.execute('SELECT count(*) n,coalesce(sum(stock),0) units,coalesce(sum(stock*price),0) value,coalesce(sum(stock<=minimum),0) low FROM products WHERE archived=0').fetchone()
    cats=c.execute('SELECT category,sum(stock) total FROM products WHERE archived=0 GROUP BY category ORDER BY total DESC').fetchall()
    low=c.execute('SELECT * FROM products WHERE archived=0 AND stock<=minimum ORDER BY stock LIMIT 8').fetchall()
    return render_template('dashboard.html',stats=stats,cats=cats,low=low,history=history_rows(5))

def filtered():
    q=request.args.get('q','').strip(); cat=request.args.get('category',''); status=request.args.get('status','')
    sql='SELECT * FROM products WHERE archived=0'; args=[]
    if q: sql+=' AND (name LIKE ? OR sku LIKE ? OR supplier LIKE ?)'; args += ['%'+q+'%']*3
    if cat: sql+=' AND category=?'; args.append(cat)
    if status=='low': sql+=' AND stock<=minimum'
    if status=='ok': sql+=' AND stock>minimum'
    sort={'name':'name','stock':'stock','price':'price','new':'id DESC'}.get(request.args.get('sort'),'name')
    return db().execute(sql+' ORDER BY '+sort,args).fetchall()

@app.get('/products')
@access()
def products():
    return render_template('products.html',products=filtered(),categories=db().execute('SELECT DISTINCT category FROM products WHERE archived=0 ORDER BY category').fetchall())

@app.route('/products/edit',methods=['POST'])
@access(True)
def edit():
    f=request.form
    try:
        sku,name,cat,supplier=[f.get(k,'').strip() for k in ('sku','name','category','supplier')]
        price,minimum=int(f['price']),int(f['minimum'])
        if not all((sku,name,cat,supplier)) or min(price,minimum)<0: raise ValueError()
        if f.get('id'): db().execute('UPDATE products SET sku=?,name=?,category=?,supplier=?,price=?,minimum=? WHERE id=? AND archived=0',(sku,name,cat,supplier,price,minimum,int(f['id'])))
        else: db().execute('INSERT INTO products(sku,name,category,supplier,price,minimum) VALUES(?,?,?,?,?,?)',(sku,name,cat,supplier,price,minimum))
        db().commit(); flash('Товар сохранён','ok')
    except (ValueError,KeyError,sqlite3.IntegrityError): flash('Проверьте поля и уникальность SKU','error')
    return redirect('/products')

@app.post('/products/<int:pid>/archive')
@access(True)
def archive(pid):
    c=db(); cur=c.execute('UPDATE products SET archived=1 WHERE id=? AND stock=0',(pid,)); c.commit()
    flash('Товар архивирован' if cur.rowcount else 'Архивировать можно только товар с нулевым остатком','ok' if cur.rowcount else 'error'); return redirect('/products')

def history_rows(limit=500):
    return db().execute('SELECT m.*,p.name,p.sku,u.name operator FROM movements m JOIN products p ON p.id=m.product_id JOIN users u ON u.id=m.user_id ORDER BY m.id DESC LIMIT ?',(limit,)).fetchall()

@app.route('/movements',methods=['GET','POST'])
@access()
def movements():
    if request.method=='POST':
        c=db()
        try:
            pid=int(request.form['product']); qty=int(request.form['quantity']); kind=request.form['kind']; note=request.form.get('note','').strip()
            if qty<=0 or kind not in ('in','out') or not note: raise ValueError()
            delta=qty if kind=='in' else -qty
            c.execute('BEGIN IMMEDIATE')
            cur=c.execute('UPDATE products SET stock=stock+? WHERE id=? AND archived=0 AND stock+?>=0',(delta,pid,delta))
            if cur.rowcount!=1: raise ValueError()
            c.execute('INSERT INTO movements(product_id,user_id,delta,note) VALUES(?,?,?,?)',(pid,g.user['id'],delta,note)); c.commit(); flash('Операция сохранена','ok')
        except (ValueError,KeyError,sqlite3.Error): c.rollback(); flash('Проверьте количество, товар и остаток','error')
        return redirect('/movements')
    return render_template('movements.html',products=db().execute('SELECT * FROM products WHERE archived=0 ORDER BY name').fetchall(),history=history_rows())

@app.route('/admin',methods=['GET','POST'])
@access(True)
def admin():
    if request.method=='POST':
        try:
            uid=int(request.form['id']); role=request.form['role']; active=int(request.form['active'])
            if uid==g.user['id'] or role not in ('admin','staff') or active not in (0,1): raise ValueError()
            db().execute('UPDATE users SET role=?,active=? WHERE id=?',(role,active,uid)); db().commit(); flash('Пользователь обновлён','ok')
        except (ValueError,KeyError): flash('Недопустимое изменение','error')
        return redirect('/admin')
    return render_template('admin.html',users=db().execute('SELECT id,name,email,role,active FROM users ORDER BY id').fetchall())

def xlsx(rows):
    # Minimal standards-compliant XLSX using inline strings (no formula execution).
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="StockFlow" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        lines=[]
        for i,row in enumerate(rows,1):
            cells=[]
            for j,v in enumerate(row):
                ref=chr(65+j)+str(i)
                cells.append(f'<c r="{ref}"><v>{v}</v></c>' if isinstance(v,int) else f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape("".join(c for c in str(v) if c in "\\t\\n\\r" or ord(c)>=32))}</t></is></c>')
            lines.append(f'<row r="{i}">{"".join(cells)}</row>')
        z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+''.join(lines)+'</sheetData></worksheet>')
    data.seek(0); return data

@app.get('/export')
@access()
def export():
    if request.args.get('type')=='history':
        rows=[['SKU','Товар','Количество','Сотрудник','Причина','Дата']]+[[r[k] for k in ('sku','name','delta','operator','note','created')] for r in history_rows(100000)]
    else:
        rows=[['SKU','Название','Категория','Поставщик','Цена (₸)','Остаток','Минимум','Стоимость (₸)']]+[[r[k] for k in ('sku','name','category','supplier','price','stock','minimum')]+[r['price']*r['stock']] for r in filtered()]
    return send_file(xlsx(rows),download_name='stockflow-report.xlsx',as_attachment=True,mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

@app.template_filter('money')
def money(v): return f'{v:,}'.replace(',',' ')+' ₸'
with app.app_context(): init()
if __name__=='__main__': app.run(host='127.0.0.1',port=int(os.getenv('PORT','5050')))
