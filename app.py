import os, uuid, time, math, jwt
from flask import Flask, request, jsonify, redirect, render_template_string
from flask_socketio import SocketIO, emit, join_room
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'mishwar-secret')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///mishwar.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')
JWT_SECRET = os.environ.get('JWT_SECRET', 'mishwar-jwt')

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), default='rider')
    car = db.Column(db.String(100), default='')
    rating = db.Column(db.Float, default=4.8)
    earnings = db.Column(db.Float, default=0)
    commission_paid = db.Column(db.Float, default=0)
    trips_count = db.Column(db.Integer, default=0)
    online = db.Column(db.Boolean, default=False)

class Ride(db.Model):
    id = db.Column(db.String(10), primary_key=True)
    rider_id = db.Column(db.Integer)
    driver_id = db.Column(db.Integer, nullable=True)
    from_lat = db.Column(db.Float); from_lng = db.Column(db.Float)
    to_lat = db.Column(db.Float); to_lng = db.Column(db.Float)
    rider_price = db.Column(db.Float)
    final_price = db.Column(db.Float, nullable=True)
    km = db.Column(db.Float, default=0)
    status = db.Column(db.String(20), default='searching')
    payment_method = db.Column(db.String(20), default='cash')
    rating = db.Column(db.Integer, nullable=True)

class Offer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ride_id = db.Column(db.String(10))
    driver_id = db.Column(db.Integer)
    price = db.Column(db.Float)

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ride_id = db.Column(db.String(10))
    sender_id = db.Column(db.Integer)
    text = db.Column(db.Text)

def haversine(lat1, lon1, lat2, lon2):
    R = 6371
    dlat, dlon = math.radians(lat2-lat1), math.radians(lon2-lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1))*math.cos(math.radians(lat2))*math.sin(dlon/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

def make_token(uid):
    return jwt.encode({'id': uid, 'exp': time.time() + 86400*7}, JWT_SECRET, algorithm='HS256')

def get_user():
    token = request.cookies.get('token')
    if not token: return None
    try:
        return User.query.get(jwt.decode(token, JWT_SECRET, algorithms=['HS256'])['id'])
    except:
        return None

AUTH_HTML = """<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>مشوار</title>
<style>body{background:#000;color:#fff;font-family:sans-serif;display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0}
.box{background:#1a1a1a;padding:30px;border-radius:20px;width:90%;max-width:380px;border:2px solid #FFD700;text-align:center}
input,select{width:100%;padding:12px;margin:8px 0;background:#111;color:#fff;border:1px solid #333;border-radius:10px;box-sizing:border-box}
.btn{width:100%;padding:13px;background:#FFD700;color:#000;border:none;border-radius:10px;font-weight:bold;font-size:16px;cursor:pointer;margin-top:8px}
h1{color:#FFD700}</style></head><body><div class="box">
<h1>🚕 مشوار</h1><p>مشوارك بسعرك</p>
<input id="f-name" placeholder="الاسم">
<input id="f-phone" placeholder="رقم الموبايل">
<input id="f-pass" type="password" placeholder="كلمة السر">
<select id="f-role" onchange="document.getElementById('f-car').style.display=this.value==='driver'?'block':'none'">
<option value="rider">راكب</option><option value="driver">سائق</option></select>
<input id="f-car" placeholder="نوع السيارة" style="display:none">
<button class="btn" onclick="go('register')">حساب جديد</button>
<button class="btn" style="background:#222;color:#FFD700;border:1px solid #FFD700" onclick="go('login')">تسجيل دخول</button>
</div><script>
async function go(t){
  const r=await fetch('/api/'+t,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
    name:document.getElementById('f-name').value,
    phone:document.getElementById('f-phone').value,
    password:document.getElementById('f-pass').value,
    role:document.getElementById('f-role').value,
    car:document.getElementById('f-car').value
  })});
  const d=await r.json();
  if(!r.ok)return alert(d.error);
  location.href=d.user.role==='driver'?'/driver':'/rider';
}
</script></body></html>"""

RIDER_HTML = """<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>راكب - مشوار</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<style>body{margin:0;background:#000;font-family:sans-serif;display:flex;justify-content:center}
.phone{width:100%;max-width:420px;height:100vh;background:#fff;display:flex;flex-direction:column}
.top{background:#111;color:#FFD700;padding:12px 15px;display:flex;justify-content:space-between;font-weight:bold}
#map{height:40vh;width:100%}.sheet{flex:1;padding:15px;overflow-y:auto}
.btn{width:100%;padding:13px;border:none;border-radius:10px;font-weight:bold;font-size:15px;margin-top:8px;cursor:pointer}
.y{background:#FFD700;color:#000}.d{background:#111;color:#FFD700}.g{background:#00c853;color:#fff}
.card{background:#f5f5f5;padding:12px;border-radius:10px;margin:8px 0;border:1px solid #ddd}
input{width:100%;padding:10px;border:1px solid #ccc;border-radius:8px;box-sizing:border-box;margin-top:5px}
.hide{display:none}.chat{height:120px;overflow-y:auto;background:#eee;padding:8px;border-radius:8px;margin-top:8px;font-size:13px}
</style></head><body><div class="phone">
<div class="top"><span>🚕 مشوار - راكب ({{ user.name }})</span>
<a href="#" onclick="fetch('/api/logout',{method:'POST'}).then(()=>location.href='/')" style="color:#fff">خروج</a></div>
<div id="map"></div>
<div class="sheet">
<div id="s1">
<h4>📍 اختر مكانك على الخريطة</h4>
<div class="card">🟢 من: <span id="from-txt">اضغط على الخريطة</span></div>
<div class="card">🔴 إلى: <span id="to-txt">اضغط على الخريطة</span></div>
<button class="btn y" id="next-btn" onclick="toPrice()" disabled>متابعة</button>
</div>
<div id="s2" class="hide">
<h4>💰 اقترح سعرك</h4>
<input id="price-inp" type="number" value="150" style="font-size:24px;text-align:center;font-weight:bold">
<button class="btn y" onclick="reqRide()">📤 إرسال الطلب</button>
</div>
<div id="s3" class="hide"><h4>👥 عروض السائقين</h4><div id="offers-box">جاري البحث...</div></div>
<div id="s4" class="hide">
<h4>🚗 رحلتك الآن</h4><div id="drv-box" class="card"></div>
<div class="chat" id="chat-box"></div>
<input id="msg-inp" placeholder="اكتب رسالة...">
<button class="btn d" onclick="sendMsg()">إرسال</button>
</div>
<div id="s5" class="hide">
<h4>💳 الدفع</h4>
<button class="btn d" onclick="pay('cash')">💵 كاش</button>
<button class="btn d" onclick="pay('card')">💳 بطاقة</button>
<button class="btn d" onclick="pay('vodafone')">📱 فودافون كاش</button>
</div>
<div id="s6" class="hide">
<h4>⭐ قيّم السائق</h4>
<button class="btn y" onclick="rate(5)">⭐⭐⭐⭐⭐ ممتاز</button>
<button class="btn d" onclick="rate(4)">⭐⭐⭐⭐ جيد</button>
<button class="btn d" onclick="rate(3)">⭐⭐⭐ مقبول</button>
</div>
</div></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://cdn.socket.io/4.7.2/socket.io.min.js"></script>
<script>
const sock=io(), myId={{ user.id }};
const map=L.map('map').setView([30.0444,31.2357],13);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png').addTo(map);
let fp,tp,step='f',rid;
if(navigator.geolocation){
  navigator.geolocation.getCurrentPosition(p=>{
    fp={lat:p.coords.latitude,lng:p.coords.longitude};
    map.setView([fp.lat,fp.lng],14);
    document.getElementById('from-txt').textContent=fp.lat.toFixed(3)+','+fp.lng.toFixed(3);
    step='t';
  });
}
map.on('click',e=>{
  if(step==='f'){
    fp={lat:e.latlng.lat,lng:e.latlng.lng};
    document.getElementById('from-txt').textContent=fp.lat.toFixed(3)+','+fp.lng.toFixed(3);
    step='t';
  }else{
    tp={lat:e.latlng.lat,lng:e.latlng.lng};
    document.getElementById('to-txt').textContent=tp.lat.toFixed(3)+','+tp.lng.toFixed(3);
    step='f';
  }
  if(fp&&tp)document.getElementById('next-btn').disabled=false;
});
function sh(id){
  ['s1','s2','s3','s4','s5','s6'].forEach(x=>document.getElementById(x).classList.add('hide'));
  document.getElementById(id).classList.remove('hide');
}
async function toPrice(){
  const r=await fetch('/api/estimate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({from_lat:fp.lat,from_lng:fp.lng,to_lat:tp.lat,to_lng:tp.lng})});
  const d=await r.json();
  document.getElementById('price-inp').value=d.suggested;
  sh('s2');
}
function reqRide(){
  sock.emit('request_ride',{from_lat:fp.lat,from_lng:fp.lng,to_lat:tp.lat,to_lng:tp.lng,price:+document.getElementById('price-inp').value});
}
sock.on('ride_created',d=>{
  rid=d.id;
  sock.emit('join_ride',{ride_id:rid});
  sh('s3');
});
sock.on('offers_update',list=>{
  document.getElementById('offers-box').innerHTML=list.map(o=>
    `<div class="card" onclick="chooseDriver(${o.driver_id})" style="cursor:pointer">
      <b>👤 ${o.driver.name}</b> (⭐${o.driver.rating})<br>
      🚗 ${o.driver.car||'سيارة'}
      <b style="float:left;color:#000;background:#FFD700;padding:2px 8px;border-radius:6px">${o.price} ج</b>
    </div>`
  ).join('');
});
function chooseDriver(id){ sock.emit('choose_driver',{ride_id:rid,driver_id:id}); }
sock.on('ride_accepted',r=>{
  sh('s4');
  document.getElementById('drv-box').innerHTML=`<b>👤 ${r.driver.name}</b> (⭐${r.driver.rating})<br>🚗 ${r.driver.car}<br><b>💰 ${r.final_price} جنيه</b>`;
});
sock.on('new_message',m=>{
  const c=document.getElementById('chat-box');
  c.innerHTML+=`<div><b>${m.sender_name}:</b> ${m.text}</div>`;
  c.scrollTop=c.scrollHeight;
});
sock.on('ride_status',d=>{ if(d.status==='completed')sh('s5'); });
function sendMsg(){
  const i=document.getElementById('msg-inp');
  if(!i.value)return;
  sock.emit('send_message',{ride_id:rid,text:i.value});
  i.value='';
}
async function pay(m){
  const r=await fetch('/api/pay',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ride_id:rid,method:m})});
  const d=await r.json();
  alert('✅ تم الدفع! رقم العملية: '+d.tx_id);
  sh('s6');
}
function rate(n){
  sock.emit('rate_driver',{ride_id:rid,rating:n});
  alert('شكراً لتقييمك!');
  location.reload();
}
</script></body></html>"""

DRIVER_HTML = """<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>سائق - مشوار</title>
<style>body{margin:0;background:#000;color:#fff;font-family:sans-serif;display:flex;justify-content:center}
.phone{width:100%;max-width:420px;height:100vh;background:#111;display:flex;flex-direction:column}
.top{background:#000;color:#FFD700;padding:12px 15px;display:flex;justify-content:space-between;font-weight:bold}
.box{flex:1;padding:15px;overflow-y:auto}.card{background:#1a1a1a;border:2px solid #FFD700;padding:15px;border-radius:12px;margin-bottom:12px}
.btn{width:100%;padding:12px;border:none;border-radius:10px;font-weight:bold;margin-top:8px;cursor:pointer}
.g{background:#00c853;color:#fff}.y{background:#FFD700;color:#000}.d{background:#222;color:#FFD700;border:1px solid #FFD700}
.chat{height:110px;overflow-y:auto;background:#222;padding:8px;border-radius:8px;margin-top:8px;font-size:13px}
input{width:100%;padding:10px;background:#222;color:#fff;border:1px solid #444;border-radius:8px;box-sizing:border-box;margin-top:5px}
</style></head><body><div class="phone">
<div class="top"><span>🚕 مشوار - سائق ({{ user.name }})</span>
<a href="#" onclick="sock.emit('driver_offline');fetch('/api/logout',{method:'POST'}).then(()=>location.href='/')" style="color:#fff">خروج</a></div>
<div class="box">
<div style="color:#0f0;margin-bottom:10px">🟢 متاح للطلبات</div>
<div id="req-box">🔔 في انتظار طلبات جديدة...</div>
<hr style="border-color:#333;margin:20px 0">
<h3 style="color:#FFD700">💰 أرباحي (عمولة مشوار 10%)</h3>
<div class="card">إجمالي الرحلات: <b>{{ user.trips_count }}</b></div>
<div class="card">العمولة: <b id="comm-box">{{ '%.0f'|format(user.commission_paid) }} جنيه</b></div>
<div class="card">مستحق السائق: <b id="net-box" style="color:#FFD700">{{ '%.0f'|format(user.earnings) }} جنيه</b></div>
</div></div>
<script src="https://cdn.socket.io/4.7.2/socket.io.min.js"></script>
<script>
const sock=io(), myId={{ user.id }};
let cur=null;
sock.on('connect',()=>sock.emit('driver_online',{}));
if(navigator.geolocation){
  navigator.geolocation.watchPosition(p=>fetch('/api/location',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({lat:p.coords.latitude,lng:p.coords.longitude})}));
}
sock.on('new_ride',r=>{
  if(cur)return;
  document.getElementById('req-box').innerHTML=`
    <div class="card">
      <b>📍 طلب رحلة جديد</b><br>
      🟢 من: ${r.from.lat.toFixed(3)},${r.from.lng.toFixed(3)}<br>
      🔴 إلى: ${r.to.lat.toFixed(3)},${r.to.lng.toFixed(3)}<br>
      <b>💰 ${r.rider_price} جنيه (${r.km} كم)</b>
      <button class="btn g" onclick="offer('${r.id}',${r.rider_price})">✅ قبول</button>
      <button class="btn d" onclick="offer('${r.id}',null)">💬 سعر آخر</button>
    </div>`;
});
function offer(id,p){
  if(!p){ p=prompt('السعر:',150); if(!p)return; }
  sock.emit('send_offer',{ride_id:id,driver_id:myId,price:+p});
  document.getElementById('req-box').innerHTML='⏳ جاري الإرسال...';
}
sock.on('driver_won',r=>{
  cur=r;
  document.getElementById('req-box').innerHTML=`
    <div class="card">
      <b style="color:#0f0">🎉 قبلت الرحلة</b><br>
      💰 ${r.final_price} جنيه
      <div class="chat" id="chat-box"></div>
      <input id="msg-inp" placeholder="رسالة...">
      <button class="btn d" onclick="sendMsg('${r.id}')">إرسال</button>
      <button class="btn g" onclick="sock.emit('ride_action',{ride_id:'${r.id}',action:'in_progress'})">🚀 بدء</button>
      <button class="btn y" onclick="done('${r.id}')">✅ إنهاء الرحلة</button>
    </div>`;
});
function sendMsg(id){
  const i=document.getElementById('msg-inp');
  if(i&&i.value){ sock.emit('send_message',{ride_id:id,text:i.value}); i.value=''; }
}
sock.on('new_message',m=>{
  const c=document.getElementById('chat-box');
  if(c){ c.innerHTML+=`<div><b>${m.sender_name}:</b> ${m.text}</div>`; c.scrollTop=c.scrollHeight; }
});
function done(id){
  sock.emit('ride_action',{ride_id:id,action:'completed'});
  cur=null;
  setTimeout(()=>document.getElementById('req-box').innerHTML='🔔 في انتظار طلبات جديدة...',1500);
}
sock.on('driver_earnings',d=>{
  document.getElementById('comm-box').textContent=Math.round(d.commission_paid)+' جنيه';
  document.getElementById('net-box').textContent=Math.round(d.earnings)+' جنيه';
});
</script></body></html>"""

@app.route('/')
def index(): return AUTH_HTML

@app.route('/rider')
def rider():
    u = get_user()
    if not u: return redirect('/')
    return render_template_string(RIDER_HTML, user=u)

@app.route('/driver')
def driver():
    u = get_user()
    if not u: return redirect('/')
    return render_template_string(DRIVER_HTML, user=u)

@app.route('/api/register', methods=['POST'])
def api_register():
    d = request.json
    if User.query.filter_by(phone=d['phone']).first():
        return jsonify({'error': 'الرقم مسجل'}), 400
    u = User(name=d['name'], phone=d['phone'], password_hash=generate_password_hash(d['password']), role=d.get('role', 'rider'), car=d.get('car', ''))
    db.session.add(u); db.session.commit()
    resp = jsonify({'ok': True, 'user': {'id': u.id, 'name': u.name, 'role': u.role}})
    resp.set_cookie('token', make_token(u.id), max_age=86400*7, httponly=True)
    return resp

@app.route('/api/login', methods=['POST'])
def api_login():
    d = request.json
    u = User.query.filter_by(phone=d['phone']).first()
    if not u or not check_password_hash(u.password_hash, d['password']):
        return jsonify({'error': 'بيانات غلط'}), 401
    resp = jsonify({'ok': True, 'user': {'id': u.id, 'name': u.name, 'role': u.role}})
    resp.set_cookie('token', make_token(u.id), max_age=86400*7, httponly=True)
    return resp

@app.route('/api/logout', methods=['POST'])
def api_logout():
    resp = jsonify({'ok': True}); resp.set_cookie('token', '', max_age=0); return resp

@app.route('/api/estimate', methods=['POST'])
def api_estimate():
    d = request.json
    km = haversine(d['from_lat'], d['from_lng'], d['to_lat'], d['to_lng'])
    return jsonify({'km': round(km, 2), 'suggested': round(20 + km * 4, 0)})

@app.route('/api/pay', methods=['POST'])
def api_pay():
    d = request.json
    r = Ride.query.get(d['ride_id'])
    if r: r.payment_method = d['method']; db.session.commit()
    return jsonify({'ok': True, 'tx_id': 'TX' + uuid.uuid4().hex[:8].upper()})

@app.route('/api/location', methods=['POST'])
def api_location():
    u = get_user()
    if u:
        d = request.json; u.lat = d['lat']; u.lng = d['lng']; db.session.commit()
    return jsonify({'ok': True})

@socketio.on('driver_online')
def d_on(data=None):
    u = get_user()
    if u:
        u.online = True; db.session.commit()
        join_room('drivers'); join_room(f'd{u.id}')

@socketio.on('driver_offline')
def d_off(data=None):
    u = get_user()
    if u: u.online = False; db.session.commit()

@socketio.on('request_ride')
def req_ride(d):
    u = get_user()
    rid = str(uuid.uuid4())[:6].upper()
    km = haversine(d['from_lat'], d['from_lng'], d['to_lat'], d['to_lng'])
    r = Ride(id=rid, rider_id=u.id, from_lat=d['from_lat'], from_lng=d['from_lng'], to_lat=d['to_lat'], to_lng=d['to_lng'], rider_price=d['price'], km=km)
    db.session.add(r); db.session.commit(); join_room(f'r{rid}')
    socketio.emit('new_ride', {'id': rid, 'rider_name': u.name, 'from': {'lat': r.from_lat, 'lng': r.from_lng}, 'to': {'lat': r.to_lat, 'lng': r.to_lng}, 'rider_price': r.rider_price, 'km': round(km, 1)}, room='drivers')
    emit('ride_created', {'id': rid})

@socketio.on('join_ride')
def join_r(d): join_room(f"r{d['ride_id']}")

@socketio.on('send_offer')
def s_offer(d):
    u = get_user()
    db.session.add(Offer(ride_id=d['ride_id'], driver_id=u.id, price=d['price'])); db.session.commit()
    offers = [{'driver_id': o.driver_id, 'driver': {'name': User.query.get(o.driver_id).name, 'car': User.query.get(o.driver_id).car, 'rating': User.query.get(o.driver_id).rating}, 'price': o.price} for o in Offer.query.filter_by(ride_id=d['ride_id']).all()]
    socketio.emit('offers_update', offers, room=f"r{d['ride_id']}")

@socketio.on('choose_driver')
def c_driver(d):
    r = Ride.query.get(d['ride_id'])
    o = Offer.query.filter_by(ride_id=r.id, driver_id=d['driver_id']).first()
    drv = User.query.get(d['driver_id'])
    r.driver_id = drv.id; r.final_price = o.price; r.status = 'accepted'; db.session.commit()
    socketio.emit('ride_accepted', {'id': r.id, 'final_price': r.final_price, 'driver': {'name': drv.name, 'car': drv.car, 'rating': drv.rating}}, room=f'r{r.id}')
    socketio.emit('driver_won', {'id': r.id, 'final_price': r.final_price}, room=f'd{drv.id}')

@socketio.on('ride_action')
def r_act(d):
    r = Ride.query.get(d['ride_id'])
    r.status = d['action']
    if d['action'] == 'completed':
        price = r.final_price or r.rider_price
        drv = User.query.get(r.driver_id)
        drv.earnings += price * 0.9; drv.commission_paid += price * 0.1; drv.trips_count += 1
        db.session.commit()
        socketio.emit('driver_earnings', {'earnings': drv.earnings, 'commission_paid': drv.commission_paid}, room=f'd{drv.id}')
    db.session.commit()
    socketio.emit('ride_status', {'id': r.id, 'status': r.status}, room=f'r{r.id}')

@socketio.on('send_message')
def s_msg(d):
    u = get_user()
    db.session.add(Message(ride_id=d['ride_id'], sender_id=u.id, text=d['text'])); db.session.commit()
    socketio.emit('new_message', {'sender_id': u.id, 'sender_name': u.name, 'text': d['text']}, room=f"r{d['ride_id']}")

@socketio.on('rate_driver')
def r_drv(d):
    r = Ride.query.get(d['ride_id'])
    if r: r.rating = d['rating']; db.session.commit()

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    socketio.run(app, host='0.0.0.0', port=port, allow_unsafe_werkzeug=True)
