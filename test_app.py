import os, tempfile, unittest, zipfile, io, re
temp=tempfile.TemporaryDirectory()
os.environ['STOCKFLOW_DB']=temp.name+'/test.db'
os.environ['SECRET_KEY']='test-only-secret'
from app import app, db

class StockFlowTests(unittest.TestCase):
    def setUp(self): self.client=app.test_client()
    def post(self,path,**data):
        with self.client.session_transaction() as s: data['csrf']=s['csrf']
        return self.client.post(path,data=data)
    def login(self,role='admin'):
        self.client.get('/login')
        return self.post('/login',email=role+'@stockflow.local',password='Stock'+role.title()+'!2026')
    def test_guest(self): self.assertEqual(self.client.get('/').status_code,302)
    def test_admin(self):
        self.assertEqual(self.login().status_code,302)
        for p in ['/','/products','/movements','/admin']: self.assertEqual(self.client.get(p).status_code,200)
    def test_staff(self):
        self.login('staff')
        self.assertEqual(self.client.get('/admin').status_code,403)
        self.assertEqual(self.post('/products/edit').status_code,403)
    def test_login_invalid(self):
        self.client.get('/login')
        self.assertIn('Неверный'.encode(),self.post('/login',email='admin@stockflow.local',password='bad').data)
    def test_csrf(self):
        self.login()
        self.assertEqual(self.client.post('/logout').status_code,400)
    def test_excel(self):
        self.login()
        r=self.client.get('/export?category=Электроника')
        self.assertEqual(r.status_code,200)
        with zipfile.ZipFile(io.BytesIO(r.data)) as z:
            self.assertIn('xl/worksheets/sheet1.xml',z.namelist())
            self.assertIn('ASUS',z.read('xl/worksheets/sheet1.xml').decode())
    def test_movement(self):
        self.login('staff'); 
        with app.app_context(): before=db().execute('SELECT stock FROM products WHERE id=1').fetchone()[0]
        self.post('/movements',product=1,quantity=3,kind='in',note='Test')
        self.post('/movements',product=1,quantity=999999,kind='out',note='Invalid')
        with app.app_context(): self.assertEqual(db().execute('SELECT stock FROM products WHERE id=1').fetchone()[0],before+3)
    def test_register(self):
        self.client.get('/register')
        r=self.post('/register',name='Test',email='test@example.com',password='SecurePass123',role='admin')
        self.assertEqual(r.status_code,302)
        with app.app_context(): self.assertEqual(db().execute("SELECT role FROM users WHERE email='test@example.com'").fetchone()[0],'staff')
if __name__=='__main__': unittest.main()
