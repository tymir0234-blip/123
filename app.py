from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_socketio import SocketIO, emit, join_room, leave_room
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import jwt
import os
import requests

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'kayzee-secret-key-2024')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///kayzee.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

CORS(app, origins="*")
db = SQLAlchemy(app)
socketio = SocketIO(app, cors_allowed_origins="*")

OPENROUTER_API_KEY = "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"

# Models
friends = db.Table('friends',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
    db.Column('friend_id', db.Integer, db.ForeignKey('user.id'))
)

group_members = db.Table('group_members',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
    db.Column('group_id', db.Integer, db.ForeignKey('group.id'))
)

channel_subscribers = db.Table('channel_subscribers',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
    db.Column('channel_id', db.Integer, db.ForeignKey('channel.id'))
)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    avatar = db.Column(db.String(500), default='default_avatar.png')
    is_online = db.Column(db.Boolean, default=False)
    last_seen = db.Column(db.DateTime, default=datetime.utcnow)
    moons = db.Column(db.Integer, default=100)
    channel_tag = db.Column(db.String(50), default=None)
    ai_model = db.Column(db.String(100), default='openai/gpt-3.5-turbo')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    friends_list = db.relationship('User', secondary=friends,
        primaryjoin=(friends.c.user_id == id),
        secondaryjoin=(friends.c.friend_id == id),
        backref='friended_by')
    
    nft_gifts = db.relationship('UserNFT', backref='owner', lazy=True)
    owned_channels = db.relationship('Channel', backref='owner', lazy=True)

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    group_id = db.Column(db.Integer, db.ForeignKey('group.id'))
    channel_id = db.Column(db.Integer, db.ForeignKey('channel.id'))
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    
    sender = db.relationship('User', foreign_keys=[sender_id])

class Group(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    avatar = db.Column(db.String(500), default='default_group.png')
    creator_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    members = db.relationship('User', secondary=group_members, backref='groups')
    messages = db.relationship('Message', backref='group', lazy=True)

class Channel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    tag = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.Text)
    avatar = db.Column(db.String(500), default='default_channel.png')
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    subscribers = db.relationship('User', secondary=channel_subscribers, backref='subscribed_channels')
    messages = db.relationship('Message', backref='channel', lazy=True)


class NFTGift(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    image = db.Column(db.String(500), nullable=False)
    price = db.Column(db.Integer, nullable=False)
    rarity = db.Column(db.String(20), default='common')
    description = db.Column(db.Text)

class UserNFT(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    nft_id = db.Column(db.Integer, db.ForeignKey('nft_gift.id'), nullable=False)
    displayed = db.Column(db.Boolean, default=False)
    purchased_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    nft = db.relationship('NFTGift')

class FriendRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    from_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    to_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(20), default='pending')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    from_user = db.relationship('User', foreign_keys=[from_user_id])
    to_user = db.relationship('User', foreign_keys=[to_user_id])

# Helper functions
def create_token(user_id):
    return jwt.encode({'user_id': user_id}, app.config['SECRET_KEY'], algorithm='HS256')

def verify_token(token):
    try:
        data = jwt.decode(token, app.config['SECRET_KEY'], algorithms=['HS256'])
        return data['user_id']
    except:
        return None

def get_current_user():
    token = request.headers.get('Authorization', '').replace('Bearer ', '')
    user_id = verify_token(token)
    if user_id:
        return User.query.get(user_id)
    return None

# Auth routes
@app.route('/api/register', methods=['POST'])
def register():
    data = request.json
    if User.query.filter_by(username=data['username']).first():
        return jsonify({'error': 'Username already exists'}), 400
    if User.query.filter_by(email=data['email']).first():
        return jsonify({'error': 'Email already exists'}), 400
    
    user = User(
        username=data['username'],
        email=data['email'],
        password_hash=generate_password_hash(data['password'])
    )
    db.session.add(user)
    db.session.commit()
    
    token = create_token(user.id)
    return jsonify({'token': token, 'user': {'id': user.id, 'username': user.username, 'moons': user.moons}})

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json
    user = User.query.filter_by(email=data['email']).first()
    if not user or not check_password_hash(user.password_hash, data['password']):
        return jsonify({'error': 'Invalid credentials'}), 401
    
    user.is_online = True
    db.session.commit()
    
    token = create_token(user.id)
    return jsonify({'token': token, 'user': {
        'id': user.id, 'username': user.username, 'avatar': user.avatar,
        'moons': user.moons, 'channel_tag': user.channel_tag, 'ai_model': user.ai_model
    }})

@app.route('/api/logout', methods=['POST'])
def logout():
    user = get_current_user()
    if user:
        user.is_online = False
        user.last_seen = datetime.utcnow()
        db.session.commit()
    return jsonify({'success': True})

# User routes
@app.route('/api/users', methods=['GET'])
def get_users():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    users = User.query.filter(User.id != user.id).all()
    return jsonify([{
        'id': u.id, 'username': u.username, 'avatar': u.avatar,
        'is_online': u.is_online, 'channel_tag': u.channel_tag
    } for u in users])

@app.route('/api/profile', methods=['GET'])
def get_profile():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    displayed_nfts = UserNFT.query.filter_by(user_id=user.id, displayed=True).all()
    return jsonify({
        'id': user.id, 'username': user.username, 'email': user.email,
        'avatar': user.avatar, 'moons': user.moons, 'channel_tag': user.channel_tag,
        'ai_model': user.ai_model,
        'displayed_nfts': [{'id': n.nft.id, 'name': n.nft.name, 'image': n.nft.image} for n in displayed_nfts]
    })

@app.route('/api/profile', methods=['PUT'])
def update_profile():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    data = request.json
    if 'avatar' in data:
        user.avatar = data['avatar']
    if 'ai_model' in data:
        user.ai_model = data['ai_model']
    if 'channel_tag' in data:
        channel = Channel.query.filter_by(tag=data['channel_tag'], owner_id=user.id).first()
        if channel:
            user.channel_tag = data['channel_tag']
    
    db.session.commit()
    return jsonify({'success': True})


# Friends routes
@app.route('/api/friends', methods=['GET'])
def get_friends():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    return jsonify([{
        'id': f.id, 'username': f.username, 'avatar': f.avatar,
        'is_online': f.is_online, 'channel_tag': f.channel_tag
    } for f in user.friends_list])

@app.route('/api/friends/request', methods=['POST'])
def send_friend_request():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    data = request.json
    existing = FriendRequest.query.filter_by(
        from_user_id=user.id, to_user_id=data['user_id'], status='pending'
    ).first()
    if existing:
        return jsonify({'error': 'Request already sent'}), 400
    
    req = FriendRequest(from_user_id=user.id, to_user_id=data['user_id'])
    db.session.add(req)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/friends/requests', methods=['GET'])
def get_friend_requests():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    requests = FriendRequest.query.filter_by(to_user_id=user.id, status='pending').all()
    return jsonify([{
        'id': r.id, 'from_user': {'id': r.from_user.id, 'username': r.from_user.username, 'avatar': r.from_user.avatar}
    } for r in requests])

@app.route('/api/friends/accept/<int:request_id>', methods=['POST'])
def accept_friend_request(request_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    req = FriendRequest.query.get(request_id)
    if not req or req.to_user_id != user.id:
        return jsonify({'error': 'Request not found'}), 404
    
    req.status = 'accepted'
    user.friends_list.append(req.from_user)
    req.from_user.friends_list.append(user)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/api/friends/reject/<int:request_id>', methods=['POST'])
def reject_friend_request(request_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    req = FriendRequest.query.get(request_id)
    if req and req.to_user_id == user.id:
        req.status = 'rejected'
        db.session.commit()
    return jsonify({'success': True})

# Groups routes
@app.route('/api/groups', methods=['GET'])
def get_groups():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    return jsonify([{
        'id': g.id, 'name': g.name, 'avatar': g.avatar,
        'members_count': len(g.members)
    } for g in user.groups])

@app.route('/api/groups', methods=['POST'])
def create_group():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    data = request.json
    group = Group(name=data['name'], creator_id=user.id)
    group.members.append(user)
    
    if 'member_ids' in data:
        for mid in data['member_ids']:
            member = User.query.get(mid)
            if member:
                group.members.append(member)
    
    db.session.add(group)
    db.session.commit()
    return jsonify({'id': group.id, 'name': group.name})

@app.route('/api/groups/<int:group_id>/members', methods=['POST'])
def add_group_member(group_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    group = Group.query.get(group_id)
    if not group:
        return jsonify({'error': 'Group not found'}), 404
    
    data = request.json
    member = User.query.get(data['user_id'])
    if member and member not in group.members:
        group.members.append(member)
        db.session.commit()
    return jsonify({'success': True})

# Channels routes
@app.route('/api/channels', methods=['GET'])
def get_channels():
    channels = Channel.query.all()
    return jsonify([{
        'id': c.id, 'name': c.name, 'tag': c.tag, 'avatar': c.avatar,
        'description': c.description, 'subscribers_count': len(c.subscribers),
        'owner': {'id': c.owner_id, 'username': User.query.get(c.owner_id).username}
    } for c in channels])

@app.route('/api/channels', methods=['POST'])
def create_channel():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    data = request.json
    if Channel.query.filter_by(tag=data['tag']).first():
        return jsonify({'error': 'Tag already exists'}), 400
    
    channel = Channel(
        name=data['name'], tag=data['tag'],
        description=data.get('description', ''), owner_id=user.id
    )
    channel.subscribers.append(user)
    db.session.add(channel)
    db.session.commit()
    return jsonify({'id': channel.id, 'name': channel.name, 'tag': channel.tag})

@app.route('/api/channels/<int:channel_id>/subscribe', methods=['POST'])
def subscribe_channel(channel_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    channel = Channel.query.get(channel_id)
    if channel and user not in channel.subscribers:
        channel.subscribers.append(user)
        db.session.commit()
    return jsonify({'success': True})

@app.route('/api/channels/<int:channel_id>/unsubscribe', methods=['POST'])
def unsubscribe_channel(channel_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    channel = Channel.query.get(channel_id)
    if channel and user in channel.subscribers:
        channel.subscribers.remove(user)
        db.session.commit()
    return jsonify({'success': True})


# NFT Shop routes
@app.route('/api/shop/nfts', methods=['GET'])
def get_shop_nfts():
    nfts = NFTGift.query.all()
    return jsonify([{
        'id': n.id, 'name': n.name, 'image': n.image,
        'price': n.price, 'rarity': n.rarity, 'description': n.description
    } for n in nfts])

@app.route('/api/shop/buy/<int:nft_id>', methods=['POST'])
def buy_nft(nft_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    nft = NFTGift.query.get(nft_id)
    if not nft:
        return jsonify({'error': 'NFT not found'}), 404
    
    if user.moons < nft.price:
        return jsonify({'error': 'Not enough moons'}), 400
    
    user.moons -= nft.price
    user_nft = UserNFT(user_id=user.id, nft_id=nft.id)
    db.session.add(user_nft)
    db.session.commit()
    
    return jsonify({'success': True, 'moons': user.moons})

@app.route('/api/my-nfts', methods=['GET'])
def get_my_nfts():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    return jsonify([{
        'id': n.id, 'nft_id': n.nft.id, 'name': n.nft.name,
        'image': n.nft.image, 'displayed': n.displayed, 'rarity': n.nft.rarity
    } for n in user.nft_gifts])

@app.route('/api/my-nfts/<int:user_nft_id>/display', methods=['POST'])
def toggle_nft_display(user_nft_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    user_nft = UserNFT.query.get(user_nft_id)
    if not user_nft or user_nft.user_id != user.id:
        return jsonify({'error': 'NFT not found'}), 404
    
    user_nft.displayed = not user_nft.displayed
    db.session.commit()
    return jsonify({'success': True, 'displayed': user_nft.displayed})

# Messages routes
@app.route('/api/messages/<int:user_id>', methods=['GET'])
def get_messages(user_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    messages = Message.query.filter(
        ((Message.sender_id == user.id) & (Message.receiver_id == user_id)) |
        ((Message.sender_id == user_id) & (Message.receiver_id == user.id))
    ).order_by(Message.timestamp).all()
    
    return jsonify([{
        'id': m.id, 'content': m.content, 'sender_id': m.sender_id,
        'timestamp': m.timestamp.isoformat(), 'sender_username': m.sender.username
    } for m in messages])

@app.route('/api/groups/<int:group_id>/messages', methods=['GET'])
def get_group_messages(group_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    messages = Message.query.filter_by(group_id=group_id).order_by(Message.timestamp).all()
    return jsonify([{
        'id': m.id, 'content': m.content, 'sender_id': m.sender_id,
        'timestamp': m.timestamp.isoformat(), 'sender_username': m.sender.username
    } for m in messages])

@app.route('/api/channels/<int:channel_id>/messages', methods=['GET'])
def get_channel_messages(channel_id):
    messages = Message.query.filter_by(channel_id=channel_id).order_by(Message.timestamp).all()
    return jsonify([{
        'id': m.id, 'content': m.content, 'sender_id': m.sender_id,
        'timestamp': m.timestamp.isoformat(), 'sender_username': m.sender.username
    } for m in messages])

# AI route
@app.route('/api/ai/ask', methods=['POST'])
def ai_ask():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    data = request.json
    question = data.get('question', '')
    
    try:
        response = requests.post(
            'https://openrouter.ai/api/v1/chat/completions',
            headers={
                'Authorization': f'Bearer {OPENROUTER_API_KEY}',
                'Content-Type': 'application/json'
            },
            json={
                'model': user.ai_model,
                'messages': [{'role': 'user', 'content': question}]
            }
        )
        result = response.json()
        answer = result['choices'][0]['message']['content']
        return jsonify({'answer': answer})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# Socket events
online_users = {}

@socketio.on('connect')
def handle_connect():
    pass

@socketio.on('user_online')
def handle_user_online(data):
    user_id = data.get('user_id')
    if user_id:
        online_users[user_id] = request.sid
        user = User.query.get(user_id)
        if user:
            user.is_online = True
            db.session.commit()
        emit('user_status', {'user_id': user_id, 'is_online': True}, broadcast=True)

@socketio.on('disconnect')
def handle_disconnect():
    for user_id, sid in list(online_users.items()):
        if sid == request.sid:
            del online_users[user_id]
            user = User.query.get(user_id)
            if user:
                user.is_online = False
                user.last_seen = datetime.utcnow()
                db.session.commit()
            emit('user_status', {'user_id': user_id, 'is_online': False}, broadcast=True)
            break

@socketio.on('join_room')
def handle_join_room(data):
    room = data.get('room')
    if room:
        join_room(room)

@socketio.on('leave_room')
def handle_leave_room(data):
    room = data.get('room')
    if room:
        leave_room(room)

@socketio.on('send_message')
def handle_send_message(data):
    sender_id = data.get('sender_id')
    content = data.get('content')
    receiver_id = data.get('receiver_id')
    group_id = data.get('group_id')
    channel_id = data.get('channel_id')
    
    message = Message(
        content=content, sender_id=sender_id,
        receiver_id=receiver_id, group_id=group_id, channel_id=channel_id
    )
    db.session.add(message)
    db.session.commit()
    
    sender = User.query.get(sender_id)
    msg_data = {
        'id': message.id, 'content': content, 'sender_id': sender_id,
        'timestamp': message.timestamp.isoformat(), 'sender_username': sender.username
    }
    
    if receiver_id:
        room = f'dm_{min(sender_id, receiver_id)}_{max(sender_id, receiver_id)}'
        emit('new_message', msg_data, room=room)
    elif group_id:
        emit('new_message', msg_data, room=f'group_{group_id}')
    elif channel_id:
        emit('new_message', msg_data, room=f'channel_{channel_id}')

# Initialize DB and seed data
def init_db():
    db.create_all()
    if not NFTGift.query.first():
        nfts = [
            NFTGift(name='Golden Star', image='⭐', price=50, rarity='common', description='A shiny golden star'),
            NFTGift(name='Diamond Heart', image='💎', price=100, rarity='rare', description='A precious diamond heart'),
            NFTGift(name='Rainbow Unicorn', image='🦄', price=200, rarity='epic', description='Magical rainbow unicorn'),
            NFTGift(name='Phoenix Fire', image='🔥', price=300, rarity='legendary', description='Eternal phoenix flame'),
            NFTGift(name='Moon Crystal', image='🌙', price=150, rarity='rare', description='Crystal from the moon'),
            NFTGift(name='Dragon Egg', image='🥚', price=500, rarity='legendary', description='Ancient dragon egg'),
            NFTGift(name='Lucky Clover', image='🍀', price=75, rarity='common', description='Four-leaf clover'),
            NFTGift(name='Crown Royal', image='👑', price=400, rarity='epic', description='Royal golden crown'),
        ]
        db.session.add_all(nfts)
        db.session.commit()

with app.app_context():
    init_db()

if __name__ == '__main__':
    socketio.run(app, debug=True, host='0.0.0.0', port=5000)
