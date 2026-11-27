import json
import math
import random
import socket
import threading
import time

HOST = 'localhost'
PORT = 8080

server = None

clients = []
ready_status = {0: False, 1: False}
nicknames = {0: 'Гравець 1', 1: 'Гравець 2'}

WIDTH, HEIGHT = 800, 600
TOP_BAR_HEIGHT = 75
PADDLE_HEIGHT = 130
BALL_RADIUS = 22
WALL_X = WIDTH - 24  # у режимі тренування тут стоїть стіна

# --- SMASH: суперудар ---
ENERGY_PER_HIT = 14  # скільки енергії дає кожен удар по м'ячу (з 100)
SMASH_SPEED_MULT = 1.5  # у скільки разів SMASH прискорює м'яч
SMASH_MIN_SPEED = 14  # мінімальна швидкість SMASH-м'яча
SMASH_MAX_SPEED = 22  # максимальна швидкість SMASH-м'яча

# --- БОНУСИ НА ПОЛІ ---
BONUS_TYPES = ['BIG', 'SMALL', 'SHIELD']
BONUS_RADIUS = 24  # розмір бонуса на полі
BONUS_LIFETIME = 10.0  # скільки секунд бонус лежить на полі
BIG_BONUS_TIME = 10.0  # BIG: власна ракетка більша на 60 px
SMALL_BONUS_TIME = 8.0  # SMALL: ракетка суперника менша на 45 px

# --- ПАРАМЕТРИ ФІЗИКИ М'ЯЧА ---
BALL_START_SPEED = 5  # стартова швидкість по X після голу
BALL_SPEEDUP = 1.05  # прискорення м'яча після кожного удару
MAX_BALL_SPEED = 16  # максимальна повна швидкість м'яча
MAX_BOUNCE_ANGLE = math.radians(60)  # макс. кут відбиття (від краю ракетки)

# --- ПАРАМЕТРИ БОТА ---
# speed - скільки пікселів за кадр рухається ракетка бота
# aim_error - на скільки пікселів бот може "промахнутись" центром ракетки
# predict - чи передбачає бот, де м'яч опиниться (з урахуванням відскоків
#           від стін), замість того щоб просто йти за поточним y м'яча
BOT_DIFFICULTIES = {
    'EASY': {'speed': 4, 'aim_error': 65, 'predict': False, 'smash': False},
    'NORMAL': {'speed': 7, 'aim_error': 45, 'predict': False, 'smash': True},
    'HARD': {'speed': 10, 'aim_error': 20, 'predict': True, 'smash': True},
}
bot_speed = BOT_DIFFICULTIES['NORMAL']['speed']
bot_aim_error = BOT_DIFFICULTIES['NORMAL']['aim_error']
bot_predict = BOT_DIFFICULTIES['NORMAL']['predict']
bot_can_smash = BOT_DIFFICULTIES['NORMAL']['smash']

paddle_y = [235, 235]
ball = {'x': WIDTH // 2, 'y': HEIGHT // 2, 'dx': 5, 'dy': 3}
scores = [0, 0]
game_started = False
countdown = 0
winner = None

bot_mode = False  # True - гра проти бота (бот = гравець 1)
train_mode = False  # True - тренування: замість другого гравця стіна
# Кольори гравців (їх вибирають на екрані ніка)
player_colors = {0: [0, 191, 255], 1: [255, 127, 80]}
win_score = 5  # до скількох очок іде гра (3 / 5 / 10)
rally = 0  # скільки ударів по ракетках підряд (серія)

# --- СТАТИСТИКА МАТЧУ (показується на екрані перемоги) ---
stats = {'hits': 0, 'max_rally': 0, 'time': 0.0}
paused = False  # пауза (клавіша V)
bonuses_enabled = False  # чи є бонуси (обирає перший гравець)
bonus = None  # бонус на полі: {'type', 'x', 'y', 'ttl'}
bonus_spawn_timer = 8.0  # через скільки секунд зʼявиться наступний бонус
effects = {
    0: {'big': 0.0, 'small': 0.0, 'shield': False},
    1: {'big': 0.0, 'small': 0.0, 'shield': False},
}
last_hitter = None  # хто останнім вдарив по м'ячу (0 / 1)

energy = [0.0, 0.0]  # енергія для SMASH у кожного гравця (0-100)
smash_armed = [False, False]  # SMASH увімкнено - наступний удар буде суперударом
ball_smash = False  # м'яч зараз летить після SMASH (для ефектів)
client_ids = {}  # сокет -> номер гравця (0 або 1)
rematch_votes = set()  # хто натиснув «Ще раз» після кінця матчу
opponent_left = False  # True, якщо суперник вийшов і ми чекаємо його
paused_by = ''  # хто поставив на паузу
bot_aim_offset = 0


def paddle_h(i):
  """Поточна висота ракетки гравця i (з урахуванням бонусів)."""
  h = PADDLE_HEIGHT
  if effects[i]['big'] > 0:
    h += 60
  if effects[i]['small'] > 0:
    h -= 45
  return h


def clear_smash():
  global ball_smash
  ball_smash = False
  for i in (0, 1):
    energy[i] = 0.0
    smash_armed[i] = False


def clear_bonuses():
  global bonus, bonus_spawn_timer, last_hitter
  bonus = None
  bonus_spawn_timer = random.uniform(6, 9)
  last_hitter = None
  for i in (0, 1):
    effects[i]['big'] = 0.0
    effects[i]['small'] = 0.0
    effects[i]['shield'] = False


def center_paddles():
  y = (HEIGHT + TOP_BAR_HEIGHT - PADDLE_HEIGHT) // 2  # (до початку - стандарт)
  paddle_y[0] = y
  paddle_y[1] = y


def reset_ball(direction):
  """Ставить м'яч у центр. direction: 1 - летить вправо, -1 - вліво."""
  global last_hitter, ball_smash
  last_hitter = None
  ball_smash = False
  ball['x'] = WIDTH // 2
  ball['y'] = (HEIGHT + TOP_BAR_HEIGHT) // 2
  ball['dx'] = BALL_START_SPEED * direction
  ball['dy'] = random.choice([-3, 3])


def restart_round(direction):
  """Скидає рахунок і м'яч (кнопка K), гра при цьому не зупиняється."""
  global winner, paused, rally
  paused = False
  rally = 0
  clear_bonuses()
  clear_smash()
  stats['hits'] = 0
  stats['max_rally'] = 0
  stats['time'] = 0.0
  scores[0] = 0
  scores[1] = 0
  winner = None
  center_paddles()
  reset_ball(direction)


def reset_match():
  """Повне скидання матчу: знову потрібна готовність і відлік."""
  global game_started
  restart_round(1)
  game_started = False
  rematch_votes.clear()


def do_rematch():
  """«Ще раз»: новий матч з відліком, обидва вважаються готовими."""
  global opponent_left
  reset_match()
  opponent_left = False
  ready_status[0] = True
  ready_status[1] = True


def handle_player_gone(player_id):
  """Гравець вийшов з матчу (ESC) або втратив звʼязок."""
  global opponent_left
  ready_status[player_id] = False
  reset_match()
  if bot_mode or train_mode:
    ready_status[1] = True  # бот / стіна завжди готові
    return
  other = 1 - player_id
  # той, хто лишився, залишається "готовим" і чекає повернення суперника
  opponent_left = ready_status[other] and other in client_ids.values()


def bounce_from_paddle(idx):
  """Відбиття м'яча від ракетки idx (0 - ліва, 1 - права).

  Кут залежить від місця удару: центр ракетки - прямо, край - під кутом
  до MAX_BOUNCE_ANGLE вгору або вниз.
  """
  global bot_aim_offset, rally, last_hitter, ball_smash
  rally += 1
  last_hitter = idx
  stats['hits'] += 1
  stats['max_rally'] = max(stats['max_rally'], rally)
  ph = paddle_h(idx)
  paddle_center = paddle_y[idx] + ph / 2
  offset = (ball['y'] - paddle_center) / (ph / 2)
  offset = max(-1.0, min(1.0, offset))

  speed = math.hypot(ball['dx'], ball['dy']) * BALL_SPEEDUP
  speed = min(speed, MAX_BALL_SPEED)
  if smash_armed[idx]:
    # SMASH! м'яч різко прискорюється
    speed = min(max(speed * SMASH_SPEED_MULT, SMASH_MIN_SPEED), SMASH_MAX_SPEED)
    smash_armed[idx] = False
    ball_smash = True
    print(f'SMASH від гравця {idx}!')
  else:
    ball_smash = False
    energy[idx] = min(100.0, energy[idx] + ENERGY_PER_HIT)

  angle = offset * MAX_BOUNCE_ANGLE
  direction = 1 if idx == 0 else -1
  ball['dx'] = direction * speed * math.cos(angle)
  ball['dy'] = speed * math.sin(angle)

  # Виштовхуємо м'яч до краю ракетки (на 2 px всередині, щоб клієнт
  # встиг відтворити звук удару), щоб він не "застрягав" у ній.
  if idx == 0:
    ball['x'] = 63 + BALL_RADIUS
  else:
    ball['x'] = WIDTH - 63 - BALL_RADIUS

  if bot_mode and idx == 1:
    bot_aim_offset = random.randint(-bot_aim_error, bot_aim_error)


def predict_ball_y():
  """Передбачає y м'яча, коли той долетить до правої ракетки."""
  target_x = WIDTH - 65 - BALL_RADIUS
  if ball['dx'] <= 0:
    return ball['y']
  steps = (target_x - ball['x']) / ball['dx']
  y = ball['y'] + ball['dy'] * steps
  min_y = TOP_BAR_HEIGHT + BALL_RADIUS
  span = (HEIGHT - BALL_RADIUS) - min_y
  y = (y - min_y) % (2 * span)
  if y > span:
    y = 2 * span - y
  return min_y + y


def update_bot():
  """Рухає ракетку бота (гравець 1) за м'ячем."""
  ph = paddle_h(1)
  center = paddle_y[1] + ph / 2
  if ball['dx'] > 0:
    base_y = predict_ball_y() if bot_predict else ball['y']
    target = base_y + bot_aim_offset  # м'яч летить до бота
  else:
    target = (HEIGHT + TOP_BAR_HEIGHT) / 2  # інакше повертаємось до центру
  diff = target - center
  if abs(diff) <= bot_speed:
    step = diff if abs(diff) > 3 else 0
  else:
    step = bot_speed if diff > 0 else -bot_speed
  new_y = paddle_y[1] + step
  paddle_y[1] = int(max(TOP_BAR_HEIGHT, min(HEIGHT - ph, new_y)))


def broadcast(extra=None):
  state = {
      'paddles': {0: paddle_y[0], 1: paddle_y[1]},
      'ball': ball,
      'scores': scores,
      'countdown': 0,
      'winner': winner,
      'nicknames': nicknames,
      'mode': 'bot' if bot_mode else ('train' if train_mode else 'pvp'),
      'colors': player_colors,
      'rematch': sorted(rematch_votes),
      'energy': [round(e, 1) for e in energy],
      'armed': list(smash_armed),
      'smash': ball_smash,
      'bonuses_enabled': bonuses_enabled and not train_mode,
      'bonus': bonus,
      'effects': effects,
      'paddle_h': {0: paddle_h(0), 1: paddle_h(1)},
      'opponent_left': opponent_left,
      'win_score': win_score,
      'rally': rally,
      'stats': stats,
      'paused': paused,
      'paused_by': paused_by,
  }
  if extra:
    state.update(extra)
  packet = json.dumps(state) + '\n'
  for c in list(clients):
    try:
      c.send(packet.encode())
    except Exception:
      pass


def handle_client(conn, player_id):
  global bot_mode, train_mode, nicknames, bot_speed, bot_aim_error
  global bot_predict, bot_can_smash
  global paused, paused_by, win_score, opponent_left, bonuses_enabled
  print(f'Гравець {player_id} підключився.')
  try:
    conn.send(f'{player_id}\n'.encode())
  except Exception as e:
    print(f'Помилка відправки ID гравцю {player_id}: {e}')
    return

  buffer = ''
  while True:
    try:
      data = conn.recv(1024).decode()
      if not data:
        break
      buffer += data
      while '\n' in buffer:
        line, buffer = buffer.split('\n', 1)
        line = line.strip()
        if not line:
          continue

        if line.startswith('MODE:'):
          mode_name = line.split(':', 1)[1]
          want_bot = mode_name == 'BOT' and player_id == 0
          want_train = mode_name == 'TRAIN' and player_id == 0
          if want_bot != bot_mode or want_train != train_mode:
            bot_mode = want_bot
            train_mode = want_train
            ready_status[0] = False
            ready_status[1] = False
            reset_match()
          if bot_mode:
            ready_status[1] = True  # бот завжди готовий
            nicknames[1] = 'Бот'
            player_colors[1] = [255, 90, 90]
            print('Режим: гра проти бота.')
          elif train_mode:
            ready_status[1] = True  # стіна завжди готова
            nicknames[1] = 'Стіна'
            player_colors[1] = [150, 160, 190]
            print('Режим: тренування.')
          else:
            if nicknames[1] in ('Бот', 'Стіна'):
              nicknames[1] = 'Гравець 2'
              player_colors[1] = [255, 127, 80]
            print('Режим: 2 гравці.')
        elif line.startswith('SCORE:'):
          # ліміт очок вибирає перший гравець (господар), поки гра не йде
          try:
            value = int(line.split(':', 1)[1])
          except ValueError:
            value = 0
          if value in (3, 5, 10) and player_id == 0 and not game_started:
            win_score = value
            print(f'Гра до {win_score} очок.')
        elif line.startswith('DIFF:'):
          level = line.split(':', 1)[1]
          if level in BOT_DIFFICULTIES:
            bot_speed = BOT_DIFFICULTIES[level]['speed']
            bot_aim_error = BOT_DIFFICULTIES[level]['aim_error']
            bot_predict = BOT_DIFFICULTIES[level]['predict']
            bot_can_smash = BOT_DIFFICULTIES[level]['smash']
            print(f'Складність бота: {level}')
        elif line.startswith('COLOR:'):
          try:
            r, g, b = [int(v) for v in line.split(':', 1)[1].split(',')]
            solo = bot_mode or train_mode
            if all(0 <= v <= 255 for v in (r, g, b)) and not (
                solo and player_id == 1
            ):
              player_colors[player_id] = [r, g, b]
          except ValueError:
            pass
        elif line.startswith('NICK:'):
          nicknames[player_id] = line.split(':', 1)[1]
          print(f'Гравець {player_id} встановив нік: {nicknames[player_id]}')
        elif line == 'READY':
          ready_status[player_id] = True
          print(f'Гравець {player_id} готовий!')
        elif line == 'PAUSE':
          # паузу можна ставити тільки під час гри (не в відліку і не після фіналу)
          if game_started and winner is None:
            paused = not paused
            paused_by = nicknames[player_id] if paused else ''
            print('Пауза увімкнена.' if paused else 'Пауза вимкнена.')
        elif line == 'REMATCH':
          if winner is not None:
            if bot_mode or train_mode:
              do_rematch()
            else:
              rematch_votes.add(player_id)
              if rematch_votes >= {0, 1} and len(client_ids) == 2:
                print('Обидва хочуть зіграти ще раз!')
                do_rematch()
        elif line == 'LEAVE':
          paused = False
          handle_player_gone(player_id)
          print(f'Гравець {player_id} вийшов у меню.')
        elif line == 'SMASH':
          if (
              game_started
              and winner is None
              and not paused
              and energy[player_id] >= 100
              and not smash_armed[player_id]
          ):
            smash_armed[player_id] = True
            energy[player_id] = 0.0
        elif line.startswith('MOVE:'):
          # керування мишкою: клієнт надсилає y центру ракетки
          if not paused:
            try:
              target = int(line.split(':', 1)[1]) - paddle_h(player_id) // 2
              paddle_y[player_id] = max(
                  TOP_BAR_HEIGHT, min(HEIGHT - paddle_h(player_id), target)
              )
            except ValueError:
              pass
        elif line.startswith('BONUS:'):
          if player_id == 0 and not game_started:
            bonuses_enabled = line.split(':', 1)[1] == '1'
            if not bonuses_enabled:
              clear_bonuses()
            print('Бонуси: ' + ('увімкнено' if bonuses_enabled else 'вимкнено'))
        elif line == 'UP' and not paused:
          paddle_y[player_id] = max(TOP_BAR_HEIGHT, paddle_y[player_id] - 25)
        elif line == 'DOWN' and not paused:
          paddle_y[player_id] = min(
              HEIGHT - paddle_h(player_id), paddle_y[player_id] + 25
          )
        elif line == 'RESTART':
          restart_round(1 if player_id == 0 else -1)
    except Exception as e:
      print(f'Помилка з гравцем {player_id}: {e}')
      break

  print(f'Гравець {player_id} відключився.')
  conn.close()
  if conn in clients:
    clients.remove(conn)
  client_ids.pop(conn, None)
  handle_player_gone(player_id)


def accept_clients():
  while True:
    try:
      conn, addr = server.accept()
    except Exception as e:
      print(f'Помилка підключення: {e}')
      break
    used_ids = set(client_ids.values())
    solo_mode = bot_mode or train_mode
    if len(used_ids) >= 2 or (solo_mode and used_ids):
      conn.close()  # місць немає
      continue
    player_id = 0 if 0 not in used_ids else 1  # вільний номер
    client_ids[conn] = player_id
    clients.append(conn)
    threading.Thread(
        target=handle_client, args=(conn, player_id), daemon=True
    ).start()


def apply_bonus(btype):
  """Бонус дістається тому, хто останнім вдарив по м'ячу."""
  global bonus, bonus_spawn_timer
  if last_hitter is not None:
    who = last_hitter
  else:
    who = 0 if ball['dx'] > 0 else 1  # м'яч щойно подано - летить від нього
  if btype == 'BIG':
    effects[who]['big'] = BIG_BONUS_TIME
  elif btype == 'SMALL':
    effects[1 - who]['small'] = SMALL_BONUS_TIME
  elif btype == 'SHIELD':
    effects[who]['shield'] = True
  print(f'Бонус {btype} дістався гравцю {who}')
  bonus = None
  bonus_spawn_timer = random.uniform(7, 12)


def tick_bonuses(dt):
  """Таймери ефектів, поява та підбирання бонусів."""
  global bonus, bonus_spawn_timer
  if not bonuses_enabled or train_mode:
    return
  for i in (0, 1):
    effects[i]['big'] = max(0.0, effects[i]['big'] - dt)
    effects[i]['small'] = max(0.0, effects[i]['small'] - dt)
    # якщо ракетка стала більшою/меншою - не виходимо за межі поля
    paddle_y[i] = int(min(paddle_y[i], HEIGHT - paddle_h(i)))
  if bonus is None:
    bonus_spawn_timer -= dt
    if bonus_spawn_timer <= 0:
      bonus = {
          'type': random.choice(BONUS_TYPES),
          'x': random.randint(260, 540),
          'y': random.randint(TOP_BAR_HEIGHT + 70, HEIGHT - 70),
          'ttl': BONUS_LIFETIME,
      }
  else:
    bonus['ttl'] -= dt
    if bonus['ttl'] <= 0:
      bonus = None
      bonus_spawn_timer = random.uniform(6, 10)
    elif (
        math.hypot(ball['x'] - bonus['x'], ball['y'] - bonus['y'])
        <= BALL_RADIUS + BONUS_RADIUS
    ):
      apply_bonus(bonus['type'])


def game_tick(dt=0.016):
  """Один кадр фізики гри (dt - скільки секунд пройшло)."""
  global winner, rally
  if winner is not None:
    return
  stats['time'] += dt

  tick_bonuses(dt)

  if bot_mode:
    update_bot()
    if bot_can_smash and energy[1] >= 100 and not smash_armed[1]:
      smash_armed[1] = True
      energy[1] = 0.0

  ball['x'] += ball['dx']
  ball['y'] += ball['dy']

  if ball['y'] - BALL_RADIUS <= TOP_BAR_HEIGHT:
    ball['y'] = TOP_BAR_HEIGHT + BALL_RADIUS
    ball['dy'] *= -1
  elif ball['y'] + BALL_RADIUS >= HEIGHT:
    ball['y'] = HEIGHT - BALL_RADIUS
    ball['dy'] *= -1

  # Тренування: м'яч відскакує від стіни справа
  if train_mode and ball['dx'] > 0 and ball['x'] + BALL_RADIUS >= WALL_X:
    ball['dx'] = -abs(ball['dx'])
    ball['x'] = WALL_X + 2 - BALL_RADIUS  # на 2 px у стіні - щоб клієнт почув удар

  # Удар по лівій ракетці (тільки коли м'яч летить до неї)
  if (
      ball['dx'] < 0
      and 20 <= ball['x'] - BALL_RADIUS <= 65
      and paddle_y[0] <= ball['y'] <= paddle_y[0] + paddle_h(0)
  ):
    bounce_from_paddle(0)
  # Удар по правій ракетці
  elif (
      not train_mode
      and ball['dx'] > 0
      and WIDTH - 65 <= ball['x'] + BALL_RADIUS <= WIDTH - 20
      and paddle_y[1] <= ball['y'] <= paddle_y[1] + paddle_h(1)
  ):
    bounce_from_paddle(1)

  # Щит рятує від одного голу: м'яч відскакує від воріт
  if not train_mode:
    if ball['x'] < 0 and effects[0]['shield']:
      effects[0]['shield'] = False
      ball['x'] = BALL_RADIUS + 2
      ball['dx'] = abs(ball['dx'])
    elif ball['x'] > WIDTH and effects[1]['shield']:
      effects[1]['shield'] = False
      ball['x'] = WIDTH - BALL_RADIUS - 2
      ball['dx'] = -abs(ball['dx'])

  if ball['x'] < 0 and train_mode:
    rally = 0  # промах: серія обривається, рахунку немає
    reset_ball(1)
  elif ball['x'] < 0:
    scores[1] += 1
    rally = 0
    if scores[1] >= win_score:
      winner = 1
    reset_ball(-1)
  elif ball['x'] > WIDTH:
    scores[0] += 1
    rally = 0
    if scores[0] >= win_score:
      winner = 0
    reset_ball(1)


def main():
  global server, game_started, countdown, opponent_left
  last_tick = time.monotonic()
  server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
  server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
  server.bind((HOST, PORT))
  server.listen(2)

  threading.Thread(target=accept_clients, daemon=True).start()
  print('Сервер запущено на порту 8080. Очікування гравців...')

  while len(clients) < 1:
    time.sleep(0.5)
  print('Гравець підключився! Очікування готовності...')

  while True:
    if not clients:
      time.sleep(0.2)
      continue

    if not game_started:
      # У режимі 2 гравців потрібні обидва клієнти, проти бота - один.
      need_second_player = (
          not bot_mode and not train_mode and len(clients) < 2
      )
      if need_second_player:
        if opponent_left:
          broadcast({'waiting_ready': True})  # покажемо, що суперник вийшов
        time.sleep(0.2)
        continue

      if ready_status[0] and ready_status[1]:
        print('Усі готові! Починаємо відлік...')
        opponent_left = False
        for i in range(3, 0, -1):
          countdown = i
          broadcast({'countdown': countdown})
          time.sleep(1)
        countdown = 0
        if ready_status[0] and ready_status[1]:  # раптом хтось вийшов
          game_started = True
          print('Гра почалася!')
      else:
        broadcast({'waiting_ready': True})
        time.sleep(0.1)
        continue

    now = time.monotonic()
    dt = min(now - last_tick, 0.1)
    last_tick = now
    if not paused:
      game_tick(dt)
    broadcast()
    time.sleep(0.016)


if __name__ == '__main__':
  main()