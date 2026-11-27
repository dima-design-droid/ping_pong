import json
import socket
from threading import Thread
import time as py_time
from pygame import *
import base64 as py_base64
import io as py_io
import math as py_math
import random as py_random

# --- НАСТРОЙКИ ПІГЕЙМ ---
WIDTH, HEIGHT = 800, 600
TOP_BAR_HEIGHT = 75
init()
mixer.init()
# Розмір монітора (до створення вікна)
_info = display.Info()
DESKTOP_SIZE = (max(_info.current_w, WIDTH), max(_info.current_h, HEIGHT))

# Гра завжди малюється на "полотні" 800x600 (canvas), а потім масштабується
# на вікно/весь екран зі збереженням пропорцій (по краях чорні смуги).
_win_scale = max(
    1.0, min(2.0, 0.85 * DESKTOP_SIZE[1] / HEIGHT, 0.9 * DESKTOP_SIZE[0] / WIDTH)
)
WINDOWED_SIZE = (int(WIDTH * _win_scale), int(HEIGHT * _win_scale))
window = display.set_mode(WINDOWED_SIZE, RESIZABLE)  # справжнє вікно
canvas = Surface((WIDTH, HEIGHT))  # логічний екран 800x600
screen = canvas  # увесь код гри малює в screen = canvas
view_info = {'ox': 0, 'oy': 0, 'scale': 1.0}
_scaled_cache = {'size': None, 'surf': None}


def logical_pos(p):
  """Координати миші у вікні -> координати на полотні 800x600."""
  sc = view_info['scale'] or 1.0
  return (
      int((p[0] - view_info['ox']) / sc),
      int((p[1] - view_info['oy']) / sc),
  )


def _blurred_strip(src_rect, size):
  """Розмите продовження краю картинки (для смуг по боках)."""
  strip = canvas.subsurface(src_rect)
  tiny = transform.smoothscale(strip, (6, 6))
  big = transform.smoothscale(tiny, (max(1, size[0]), max(1, size[1])))
  big.fill((150, 150, 150), special_flags=BLEND_RGB_MULT)  # трохи темніше
  return big


def draw_ambient_bars(win, ox, oy, dw, dh, ww, wh):
  """Замість чорних смуг - м'яке розмите світіння, що продовжує картинку."""
  try:
    if ox > 0:
      strip_w = 200
      win.blit(_blurred_strip(Rect(0, 0, strip_w, HEIGHT), (ox, wh)), (0, 0))
      right_w = ww - (ox + dw)
      if right_w > 0:
        win.blit(
            _blurred_strip(Rect(WIDTH - strip_w, 0, strip_w, HEIGHT), (right_w, wh)),
            (ox + dw, 0),
        )
    if oy > 0:
      strip_h = 150
      win.blit(_blurred_strip(Rect(0, 0, WIDTH, strip_h), (ww, oy)), (0, 0))
      bottom_h = wh - (oy + dh)
      if bottom_h > 0:
        win.blit(
            _blurred_strip(Rect(0, HEIGHT - strip_h, WIDTH, strip_h), (ww, bottom_h)),
            (0, oy + dh),
        )
  except Exception:
    pass  # якщо не вийшло - просто лишаються чорні смуги


def present_frame():
  """Показує кадр: масштабує canvas на все вікно зі збереженням пропорцій."""
  win = display.get_surface() or window  # pygame сам змінює розмір після resize
  ww, wh = win.get_size()
  scale = min(ww / WIDTH, wh / HEIGHT)
  dw, dh = max(1, int(WIDTH * scale)), max(1, int(HEIGHT * scale))
  ox, oy = (ww - dw) // 2, (wh - dh) // 2
  view_info['ox'], view_info['oy'], view_info['scale'] = ox, oy, dw / WIDTH
  if (dw, dh) != (ww, wh):
    win.fill((0, 0, 0))
    draw_ambient_bars(win, ox, oy, dw, dh, ww, wh)
  if (dw, dh) == (WIDTH, HEIGHT):
    win.blit(canvas, (ox, oy))
  else:
    try:
      if _scaled_cache['size'] != (dw, dh):
        _scaled_cache['surf'] = Surface((dw, dh), 0, canvas)
        _scaled_cache['size'] = (dw, dh)
      transform.smoothscale(canvas, (dw, dh), _scaled_cache['surf'])
      win.blit(_scaled_cache['surf'], (ox, oy))
    except Exception:
      win.blit(transform.scale(canvas, (dw, dh)), (ox, oy))
  display.flip()


clock = time.Clock()
display.set_caption("CYBER PONG")

# --- МУЗИКА ТА ЗВУКИ ---
try:
  mixer.music.load('danyvin-chill-rnb-621264.mp3')
  mixer.music.play(-1)
  mixer.music.set_volume(0.15)
except Exception as e:
  print(f'Музичний файл не знайдено: {e}')

try:
  bounce_sound = mixer.Sound('CYBER PONG.wav')
  bounce_sound.set_volume(0.35)
except Exception as e:
  print(f'Звук удару CYBER PONG.wav не знайдено: {e}')
  bounce_sound = None

# Звук перемоги (файл win.wav)
try:
  win_sound = mixer.Sound('win.wav')
  win_sound.set_volume(0.35)
except Exception as e:
  print(f'Звук перемоги win.wav не знайдено: {e}')
  win_sound = None

# Звук поразки (файл fail.wav)
try:
  fail_sound = mixer.Sound('fail.wav')
  fail_sound.set_volume(0.35)
except Exception as e:
  print(f'Звук поразки fail.wav не знайдено: {e}')
  fail_sound = None

# Звук гола (файл gool.wav)
try:
  gool_sound = mixer.Sound('gool.wav')
  gool_sound.set_volume(0.35)
except Exception as e:
  print(f'Звук гола gool.wav не знайдено: {e}')
  gool_sound = None

# --- ЗМІННІ ДЛЯ ЗВ'ЯЗКУ З СЕРВЕРОМ ---
client = None
my_id = None
buffer = ''
game_state = {}
connected_to_server = False
player_nickname = 'Player'


reconnect_hook = None  # функція, яку викликаємо після (пере)підключення


def connect_to_server_thread():
  """Підключається до сервера і сам перепідключається після розриву."""
  global client, my_id, connected_to_server, buffer, game_state
  while True:
    if connected_to_server:
      py_time.sleep(0.5)
      continue
    try:
      temp_client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
      temp_client.settimeout(3)
      temp_client.connect(('localhost', 8080))

      id_data = b''
      while not id_data.endswith(b'\n'):
        chunk = temp_client.recv(1)
        if not chunk:
          raise ConnectionError('сервер закрив зʼєднання')
        id_data += chunk
      temp_client.settimeout(None)

      my_id = int(id_data.decode().strip())
      client = temp_client
      buffer = ''
      connected_to_server = True
      print(f'Підключено до сервера! Мій ID: {my_id}')
      Thread(target=receive_data, args=(temp_client,), daemon=True).start()
      if reconnect_hook:
        reconnect_hook()  # якщо були в грі - знову повідомляємо, що готові
    except Exception:
      py_time.sleep(1)


def receive_data(conn):
  global buffer, game_state, connected_to_server
  while True:
    try:
      data = conn.recv(4096).decode()
      if not data:
        break
      buffer += data
      parts = buffer.split('\n')
      if len(parts) > 1:
        latest_packet = None
        for p in reversed(parts[:-1]):
          if p.strip():
            latest_packet = p
            break
        if latest_packet:
          game_state = json.loads(latest_packet)
        buffer = parts[-1]
    except Exception:
      break
  # зв'язок втрачено - connect_to_server_thread підключить знову
  if client is conn:
    connected_to_server = False
    game_state = {}
  try:
    conn.close()
  except Exception:
    pass


Thread(target=connect_to_server_thread, daemon=True).start()

# --- ШРИФТИ ---
font_win = font.Font(None, 72)
font_main = font.Font(None, 36)
font_menu = font.Font(None, 54)


# --- ФУНКЦІЯ ДЛЯ НЕОНОВОГО ТЕКСТУ ---
def draw_neon_text(
    surface,
    text,
    font_obj,
    text_color,
    center_pos,
    glow_color=(0, 100, 50),
):
  shadow_surface = font_obj.render(text, True, glow_color)
  text_surface = font_obj.render(text, True, text_color)
  rect = text_surface.get_rect(center=center_pos)
  surface.blit(shadow_surface, (rect.x + 3, rect.y + 3))
  surface.blit(shadow_surface, (rect.x - 1, rect.y - 1))
  surface.blit(text_surface, rect)
  return rect


# --- ФУНКЦІЇ ОБРОБКИ ЗОБРАЖЕНЬ ---
def remove_background(surface):
  surface = surface.convert_alpha()
  w, h = surface.get_size()
  bg_color = surface.get_at((0, 0))
  if bg_color.a == 0:
    return surface
  visited = [[False] * h for _ in range(w)]
  queue = []

  def is_bg(c):
    return (
        abs(c.r - bg_color.r) < 35
        and abs(c.g - bg_color.g) < 35
        and abs(c.b - bg_color.b) < 35
    )

  for x in range(w):
    for y in [0, h - 1]:
      if is_bg(surface.get_at((x, y))):
        queue.append((x, y))
        visited[x][y] = True
  for y in range(h):
    for x in [0, w - 1]:
      if not visited[x][y] and is_bg(surface.get_at((x, y))):
        queue.append((x, y))
        visited[x][y] = True
  while queue:
    x, y = queue.pop(0)
    surface.set_at((x, y), (0, 0, 0, 0))
    for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
      nx, ny = x + dx, y + dy
      if 0 <= nx < w and 0 <= ny < h and not visited[nx][ny]:
        visited[nx][ny] = True
        if is_bg(surface.get_at((nx, ny))):
          queue.append((nx, ny))
  return surface


def remove_checkerboard(surface):
  surface = surface.convert_alpha()
  w, h = surface.get_size()
  for x in range(w):
    for y in range(h):
      c = surface.get_at((x, y))
      if (
          c.r > 190
          and c.g > 190
          and c.b > 190
          and abs(c.r - c.g) < 15
          and abs(c.r - c.b) < 15
      ):
        surface.set_at((x, y), (0, 0, 0, 0))
  return surface


# --- РОЗМІР М'ЯЧА ---
BALL_SIZE = 44
BALL_RADIUS = BALL_SIZE // 2

# --- ЗАВАНТАЖЕННЯ РЕСУРСІВ ---
try:
  menu_bg_image = image.load('images (6).png').convert()
  menu_bg_image = transform.smoothscale(menu_bg_image, (WIDTH, HEIGHT))
except Exception:
  menu_bg_image = None

try:
  bg_image = image.load('background.jpg').convert()
  bg_image = transform.smoothscale(bg_image, (WIDTH, HEIGHT))
except Exception:
  bg_image = None

# Задній фон магазину (shop.png) + затемнення, щоб текст добре читався
SHOP_DARKEN = 150  # 0 - без затемнення, 255 - майже чорний
try:
  shop_bg = image.load('shop.png').convert()
  shop_bg = transform.smoothscale(shop_bg, (WIDTH, HEIGHT))
  shop_overlay = Surface((WIDTH, HEIGHT), SRCALPHA)
  shop_overlay.fill((15, 10, 30, SHOP_DARKEN))
except Exception:
  shop_bg = None
  shop_overlay = None

# Задній фон для верхньої панелі з ніками та рахунком (fon.png)
try:
  top_bar_bg = image.load('fon.png').convert()
  top_bar_bg = transform.scale(top_bar_bg, (WIDTH, TOP_BAR_HEIGHT))
except Exception:
  top_bar_bg = None

# 3 скіни м'яча (3-й — особливий скин `374f8207.jpeg`)
ball_skins = ['ball.png', 'image_2c26e2.jpg', '374f8207.jpeg']
current_skin_index = 0


# Обрізка до квадрата навколо м'яча (щоб широке фото не стискалось)
BALL_CROPS = {'image_2c26e2.jpg': (277, 45, 470, 470)}


def load_ball_skin(filename, size=BALL_SIZE):
  try:
    img = image.load(filename)
    if filename in BALL_CROPS:
      img = img.subsurface(Rect(BALL_CROPS[filename])).copy()
    img = transform.smoothscale(img, (size, size))
    return remove_background(img)
  except Exception:
    fallback = Surface((size, size), SRCALPHA)
    draw.circle(fallback, (255, 100, 0), (size // 2, size // 2), size // 2)
    return fallback


# Маленькі квадратні превʼю скінів для магазину
PREVIEW_SIZE = 44
HOVER_SCALE = 1.3  # у скільки разів збільшується скін при наведенні
skin_previews = [load_ball_skin(f, PREVIEW_SIZE) for f in ball_skins]
# Окремі збільшені версії (чітка картинка без розмиття)
skin_previews_big = [
    load_ball_skin(f, int(PREVIEW_SIZE * HOVER_SCALE)) for f in ball_skins
]

# Кольори рамок для кожного скіна
SKIN_COLORS = [(255, 127, 80), (70, 130, 180), (0, 191, 255)]


ball_image = load_ball_skin(ball_skins[current_skin_index])

try:
  paddle_image = image.load('paddle.png')
  paddle_image = transform.smoothscale(paddle_image, (45, 130))
  paddle_image = remove_checkerboard(paddle_image)
except Exception:
  paddle_image = None

# --- СКІНИ РАКЕТОК ---
# 0 - класична (paddle.png), 1 - тенісна, 2 - бадмінтонна
paddle_skin_files = ['paddle.png', 'racket_tennis.png', 'racket_badminton.png']
current_paddle_index = 0


# Вбудовані копії нових ракеток (щоб працювало, навіть якщо PNG-файлів немає поруч)
RACKET_DATA = {
    'racket_tennis.png': (
        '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'
        'TqfzHhZe3759AREE6JUstDY3QIPdDun9hsHX3x6AqMgMbvzDj7CpOQ9NygyH8p27v7jN0vy3O9fOmfrI7NnkwaAR679coTM/P18ymUzEvILev/'
        '964LsLNXfKHzxqGZvZe/DgNc0djo8tDRo5InLwnID9WqBbduoHQwYNmNzp7iRiYiKIo0dPrGQY5sSIESOOBwIBAiGUc/To0flDhgx5kaZphSAI'
        'glarfbW0tDR6wIABZpvNxmq1WtHlcm0mCOKX++6775goiritrU3t9Xo/z8zMfD0yMtJKURScPn166JAhQ6YPHDhwht1upxiGES0Wy3vdu3dvSU'
        '9P3yrLsuz1ejPb29vn9+nTZ4HBYPCJoghRUVGzOzs7R0yaNCm/srISh4eHy5IkfeV2uz8YPHhwGUII1dXVJQiC8EG3bt1e0mq1kopRiZV3yicm'
        'xOuGDxly/7rSUu4znSFGq49PPVjwUNQvby7dccjncsDMBQs+RgiJGGMZbd783y84a7pbXAttKz71yJDx86QX5u48gDEOn/bOV66Hpn2Ay5rw0/'
        'OXrJ2+5sN1FowLda+/HqkBAMjPy988f/78e+EGJSUl/f9eSOadd955b+LEid/+DULn0sSJEyd3/eIKCgosDzzwwD3o+bFjx45btWpVeddxU6dO'
        'PbRly5YNXeB5jK+88krV/v37k7sU2Pl02bJldX+XOsLDwwd2yTiIefnll/9i+H/+xcmvF8x67pBao4dXlxbdeW9nBf7iMn7n20v4+ecKNuFZy3'
        'f/lhdE8A3B8/+3a86aESGbTCaiYPKIwxfOXS2zOLhHtlyByem9M/Kqytp/WLJ0+6JHH77vYnvLaXL3oaZUisq0FxQ8wRn0hszIqMhASLV1u90a'
        'jUajnTRpUvpzzz1Xt2XLFkSSpEqr1bJBFVxBUVRAoVAQkZGRPYLGG40kSTTLsmj48OHhqampfDCOL1UQBDKUIrd//35my5Yt/TDGFaGI/z59+i'
        'RcuXJFam1tpQsKCujKykqsUqlYp9NJB2Mx8LZt26C+vp4cNGiQPikpiY6NjUUAYHC73XRcXFx4t26vOktKzJJanRinD9MJ72775aPK25YMQ4T2'
        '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'
    ),
    'racket_badminton.png': (
        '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'
        'oA/H8dKMnBbROeRAAAAABJRU5ErkJggg=='
    ),
}

def load_paddle_skin(i):
  name = paddle_skin_files[i]
  try:
    if i == 0:
      img = image.load(name)
      img = transform.smoothscale(img, (45, 130))
      return remove_checkerboard(img)  # класична ракетка зі світлим фоном
    try:
      img = image.load(name)  # файл лежить поруч з грою
    except Exception:
      raw = py_base64.b64decode(RACKET_DATA[name])  # вбудована копія
      img = image.load(py_io.BytesIO(raw), name)
    img = img.convert_alpha()  # нові ракетки вже без фону
    return transform.smoothscale(img, (45, 130))
  except Exception as err:
    print(f'Не вдалося завантажити ракетку {name}: {err}')
    return None


paddle_skins = [load_paddle_skin(i) for i in range(len(paddle_skin_files))]
if paddle_skins[0] is None:
  paddle_skins[0] = paddle_image
paddle_image = paddle_skins[current_paddle_index]


def make_paddle_preview(i, h):
  """Вузька превʼю ракетки заввишки h пікселів (пропорції як у грі)."""
  img = paddle_skins[i]
  w = max(1, round(45 * h / 130))
  if img is None:
    fallback = Surface((w, h), SRCALPHA)
    fallback.fill((0, 255, 0))
    return fallback
  return transform.smoothscale(img, (w, h))


paddle_previews = [make_paddle_preview(i, PREVIEW_SIZE) for i in range(3)]
paddle_previews_big = [
    make_paddle_preview(i, int(PREVIEW_SIZE * HOVER_SCALE)) for i in range(3)
]

# Вбудовані копії нових полів (щоб працювало, навіть якщо файлів немає поруч)
FIELD_DATA = {
    'poles.png': (
        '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'
        'iZ05lLb2BtRSbd2XlbR0BdtCjJtY0uiptoERMrVNSzUpK1CSmKZPQkiSk7DVj2uTIuZyecrBXolpLB1+eotPq0/JQ2xNsiQIrmI9MyrcYzOTNu'
        '3j9Fy3PRq8f1L1jNHOW5fomze76qfzHjxei+4TGeA/4GdwjeRf7k7TzaW3FsVS9bT1frb+0b+LXaUVjrbu0yPYy/8ANjlLb9axuvSXcI3kX+5O'
        '0bhG8i/3J2nm1v4tdpRWOtu7Rv4tdpRWOtu7R2MvfNjlJ1rG69JdwjeRf7k7RuEbyL/cnaebW/i12lFY627tG/i12lFY627tHYy982OUnWsbr0'
        'l3CN5F/uTtG4RvIv8AcnaebW/i12lFY627tG/i12lFY627tHYy982OUnWsbr0l3CN5F/uTtG4RvIv9ydp5tb+LXaUVjrbu0Jbi16rdvorHW3do'
        '7GXvmxyk61jdeku4RvIv9ydo3CN5F/uTtPNvfva/H/qesdbd2mN/Nr9J6x1t3aOxl/5scpOtY3XpLuEbyL/cnaNwjeRf7k7Tza38Wv0nrHW3dp'
        'nfva/Sesdbd2jsZe+bHKTrWN16SbhG8i/3J2jcI3kX+5O082t/FrtKKx1t3aN/FrtKKx1t3aOxl75scpOtY3XpLuEbyL/cnaNwjeRf7k7Tza38'
        'Wu0orHW3do38Wu0orHW3do7GXvmxyk61jdeku4RvIv8AcnaNwjeRf7k7Tza38Wu0orHW3do38Wu0orHW3do7GXvmxyk61jdeku4RvIv9ydo3CN'
        '5F/uTtPNrfxa7Sisdbd2jfxa7Sisdbd2jsZe+bHKTrWN16S7hG8i/3J2jcI3kX+5O082t/FrtKKx1t3aN/FrtKKx1t3aOxl75scpOtY3XpLuEb'
        'yL/cnaNwjeRf7k7Tza38Wu0orHW3do38Wu0orHW3do7GXvmxyk61jdeku4RvIv8AcnaNwjeRf7k7Tza38Wu0orHW3do38Wu0orHW3do7GXvmxy'
        'k61jdeku4RvIv9ydo3CN5F/uTtPNrfxa7Sisdbd2jfxa7Sisdbd2jsZe+bHKTrWN16S7hG8i/3J2jcI3kX+5O082t/FrtKKx1t3aN/NrtKKx1t'
        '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'
    ),
    'pole.png': (
        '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'
        'lafA2bHDrQVTy3WsfVb+akjJeKiqBGwlWuqqAQbbdt1SSVjywmzgb2sbW9aUkVVWzNigjAc7ZrDbYIDJMjaz31ExbZvIsrVuwXD2YfQtgDgX75'
        'Dzq4jcoJCIiAKG65KiqesqGwRue87ORATPma35QHWvGSre3a2MuVBDOZgHyEHbs2Kva5gjNuZAeD8Se3x6cjqcvairopzqglr+UE7lRVTmq01b'
        '3sk143atuZTgjJl4O23Koq05fr+6qcsLrvZtPUrq119igkiiIgCIiAIiIAiIgJSBzBLDmCmslkIPCppaapp5Keop4ZoZBZ8cjA5rusHeoQUdNT'
        'wCCCmhiiA1dRjA1tuawVRZEMsvGCDQAAAAFEADciIQEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAER'
        'EAREQBERAEREAREQBERAEREAREQBERAEREAREQEHkBtydixzH5rYpEx/gttcdKyN4BaQVYc10bpYWVUYu6MWsN5QFPDUgOuLbele76rWG8DqKx'
        'llUQNbbYb9u0L27sFhfXAO7ZdSQXOoluHHXN1baiYBxLrG45V4T1Qb8o26lRzPfLK2KMF73GzWjeUIMuybJekn1STZ2y6yJh8Ec/KsdpanDcs4'
        'C6qxeupaKFo/OzzShjGu5rnlWuMz8JTRrhMr4aOprcXmabWpICGk9DnWBWuU4x9WWtPpL9Q8VQb+xukutzIHEnYFoWHhFCopm1VLovznNTu3St'
        'gYWnqO5MM4UOSziBosbwfHsHlGwtmpxI8HpYy7h6lgroP5lh8K1nYb8UHcljb/ADWF5U0n5HzQWMwfMFJNM424mR/FyA82q7bdZBmHGqbAsFrM'
        'XrY5jT0rC9/Ft1iQOYLapJrKKc6bIT2Ti0+jRV19DS1sYZURNfbceUKxT5Po3uvFWVUfRcO/msCwjhG6O8VxKgw6idi7qmtlbFE11C9ouek7PU'
        'twh12a1j1KIzjLmmZX6a2h4tjgx2DKFGHAz1E0wHIWtaPuV8o6Glo4wynhawDmG1VI3KDzqtvYnqWRpIAAEkcu9RusS0kaQMv5AwWPFswPqGU0'
        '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'
        'UhN9j3OAksOq/rWkeF9jhkqsBy6yS7YZDWS87rAtseixK0aie2ts1Wy2wbNABjYY2RCQuvtv88c5UVG4tawttDL7w1QXnfqclBERQAiIgCIiAI'
        'iIAiIgCIiAIiIAiIgCIiAIiIAiIgCIiAIiIAiIgCIiAIiIAiIgCIiAIiIAiIpAW+OB6z+msYPMwLQ4W/eB3txLGncoYFa0f8+JY0/8xFPwwQPh'
        'Dg7m7Dxbtq0WRYu6HLfHDBaBjWCOG8scFoe5NyeU3WOqX8WTMNR/NZBERVjUEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAEREARE'
        'QBERAEREAREQBERAEREA5+q3oTVfI0sY4teRZruY8iWJTkI23PMpB2foKx1maNFOEV0/hytgNNVMceVpIIPo2+lXvJb5KeLEMDnkdNJhc5YyR9'
        'rujf4bfQAdX0LS/A8x385jmW5nAOa9tZG3od4Jt6lufEpRQZ5wyUmzcSifRuFthe0GS/XYb/AEL0OlnurR1qZb4JmTMs4nZzWU+qL3spIbFtwS'
        'QNgXorBtCIiAIiICDiA0kqhxGsFHRzVL2bIYjK7bvAF7dexVsgu07CbbRZYtnJktaMOwSKR7BiFQOMkb8hsZ13X/iA1fSgKnJtB3Ll6me4nWl1'
        '53axubyOLrk8tgbLjnTFjbsxaU8fxEu1omStpYbG7Q2MapI6yLrrjSpj0GVtHWNY0Xljael1Y9UbnOOowD0kLhtrpZG8ZNql7yXPIO99/D+9cr'
        'iNnpAp6uWMRJib32W2i3QOZQRFyigEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAEREAREQBb+4Hbf0'
        '7Gjf5IC0CugOB4P0nGn8mxWtH/ORv0/8xHnwwhbE8Gd81pWg7/JtyXW/+GE39Owc84K0ASDtHMp1nK2Rjf8AzWERFUNQREQBERAEREAREQBERA'
        'EREAREQBERAEREAREQBERAEREAREQBERAEREAREQBERAEREAREQDbzqLfGFt99iglgdhNhylSDLdDmOvy7pVy9iUj9WGV5pqlt7B7ZPBYSehxu'
        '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'
        'dMKliKNkIRgsRP/9k='
    ),
}

# --- СКІНИ ПОЛІВ ---
# 0 - класичне (background.jpg), 1 - особливе (poles.png), 2 - секретне (pole.png)
field_skin_files = [None, 'poles.png', 'pole.png']
current_field_index = 0


def load_field_skin(i):
  if i == 0:
    return bg_image  # класичне поле - твій поточний фон
  name = field_skin_files[i]
  try:
    try:
      img = image.load(name)  # файл лежить поруч з грою
    except Exception:
      raw = py_base64.b64decode(FIELD_DATA[name])  # вбудована копія
      img = image.load(py_io.BytesIO(raw), name)
    return transform.smoothscale(img.convert(), (WIDTH, HEIGHT))
  except Exception as err:
    print(f'Не вдалося завантажити поле {name}: {err}')
    return None


field_skins = [load_field_skin(i) for i in range(3)]


def make_field_preview(i, size):
  img = field_skins[i]
  if img is None:
    fallback = Surface((size, size))
    fallback.fill((60, 120, 60))
    return fallback
  return transform.smoothscale(img, (size, size))


field_previews = [make_field_preview(i, PREVIEW_SIZE) for i in range(3)]
field_previews_big = [
    make_field_preview(i, int(PREVIEW_SIZE * HOVER_SCALE)) for i in range(3)
]

# --- СТАНИ ГРИ ---
STATE_MENU = 0
STATE_GAME = 1
STATE_SHOP = 2
STATE_NICKNAME = 3
STATE_SETTINGS = 4
STATE_PADDLE_SHOP = 5
STATE_ACHIEVEMENTS = 6
STATE_FIELD_SHOP = 7
current_state = STATE_MENU

is_ready = False
game_mode = 'pvp'  # 'pvp' - 2 гравці, 'bot' - гра проти бота
bot_difficulty = 'NORMAL'  # 'EASY' / 'NORMAL' / 'HARD'
win_score_setting = 5  # до скількох очок гра
bonuses_setting = True  # бонуси на полі (вибирає перший гравець)
WIN_SCORE_OPTIONS = [3, 5, 10]

# --- СТАТИСТИКА ЗА ВЕСЬ ЧАС (зберігається у settings.json) ---
total_wins = 0
total_losses = 0
best_rally_ever = 0

# --- КОЛІР НІКА ---
NICK_COLORS = [
    (0, 191, 255),
    (0, 255, 120),
    (255, 215, 0),
    (255, 127, 80),
    (255, 90, 200),
    (180, 120, 255),
    (255, 90, 90),
    (255, 255, 255),
]
nick_color_index = 0

# --- ДОСЯГНЕННЯ ---
ACHIEVEMENTS = [
    ('first_win', 'Перша перемога', 'Виграй будь-який матч'),
    ('hard_win', 'Залізний бот', "Виграй у бота на складності «Важко»"),
    ('rally20', 'Серія 20 ударів', "Відбий м'яч 20 разів підряд"),
    ('rally50', 'Майстер рали', "Відбий м'яч 50 разів підряд"),
    ('shutout', 'Сухий рахунок', 'Виграй, не пропустивши жодного голу'),
    ('wins10', 'Ветеран', 'Здобудь 10 перемог'),
    ('train30', 'Стіна не встоїть', 'Серія 30 ударів у тренуванні'),
    ('stylish', 'Модник', "Обери м'яч і ракетку не з класичних"),
]
unlocked = set()  # id відкритих досягнень
toast_queue = []  # черга сповіщень про нові досягнення
toast_text = ''
toast_timer = 0
TOAST_FRAMES = 200


def unlock(achievement_id):
  if achievement_id in unlocked:
    return
  unlocked.add(achievement_id)
  for aid, name, _desc in ACHIEVEMENTS:
    if aid == achievement_id:
      toast_queue.append(name)
  save_settings()
DIFFICULTY_ORDER = ['EASY', 'NORMAL', 'HARD']
DIFFICULTY_NAMES = {'EASY': 'Легко', 'NORMAL': 'Нормально', 'HARD': 'Важко'}
DIFFICULTY_COLORS = {
    'EASY': (0, 255, 120),
    'NORMAL': (255, 215, 0),
    'HARD': (255, 90, 90),
}

# --- КНОПКИ ТА ЕЛЕМЕНТИ ІНТЕРФЕЙСУ ---
btn_grati = Rect(0, 0, 0, 0)
btn_bot = Rect(0, 0, 0, 0)
btn_magazine = Rect(0, 0, 0, 0)
btn_exit = Rect(0, 0, 0, 0)
btn_back = Rect(0, 0, 0, 0)
btn_confirm_nick = Rect(0, 0, 0, 0)
btn_skin1 = Rect(0, 0, 0, 0)
btn_skin2 = Rect(0, 0, 0, 0)
btn_skin3 = Rect(0, 0, 0, 0)
btn_settings = Rect(0, 0, 0, 0)
btn_back_settings = Rect(0, 0, 0, 0)
btn_sound_toggle = Rect(0, 0, 0, 0)
btn_fullscreen = Rect(0, 0, 0, 0)
btn_trail = Rect(0, 0, 0, 0)
btn_difficulty = Rect(0, 0, 0, 0)
btn_win_score = Rect(0, 0, 0, 0)
btn_paddle_shop = Rect(0, 0, 0, 0)
menu_rects = {}  # зони кліку кнопок головного меню
btn_back_ach = Rect(0, 0, 0, 0)
btn_rematch = Rect(0, 0, 0, 0)
btn_field_shop = Rect(0, 0, 0, 0)
btn_bonus_toggle = Rect(0, 0, 0, 0)
btn_back_field = Rect(0, 0, 0, 0)
field_rects = [Rect(0, 0, 0, 0)] * 3
nick_color_rects = []
btn_back_paddle = Rect(0, 0, 0, 0)
paddle_rects = [Rect(0, 0, 0, 0)] * 3

# --- НАЛАШТУВАННЯ ЗВУКУ ---
music_volume = 0.15  # гучність фонової музики (0.0 - 1.0)
sfx_volume = 0.35  # гучність звуку удару (0.0 - 1.0)
goal_volume = 0.35  # гучність звуку гола
result_volume = 0.35  # гучність фанфар перемоги / звуку поразки
sound_enabled = True  # загальний вимикач звуку
dragging_slider = None  # який повзунок зараз тягнемо: 'music' / 'sfx'

MUSIC_TRACK = Rect(WIDTH // 2 - 150, 150, 300, 10)
SFX_TRACK = Rect(WIDTH // 2 - 150, 205, 300, 10)
GOAL_TRACK = Rect(WIDTH // 2 - 150, 260, 300, 10)
RESULT_TRACK = Rect(WIDTH // 2 - 150, 315, 300, 10)

settings_overlay = Surface((WIDTH, HEIGHT), SRCALPHA)
settings_overlay.fill((10, 5, 25, 150))


def apply_volumes():
  on = 1 if sound_enabled else 0
  try:
    mixer.music.set_volume(music_volume * on)
  except Exception:
    pass
  if bounce_sound:
    bounce_sound.set_volume(sfx_volume * on)
  if gool_sound:
    gool_sound.set_volume(goal_volume * on)
  if win_sound:
    win_sound.set_volume(result_volume * on)
  if fail_sound:
    fail_sound.set_volume(result_volume * on)


def draw_slider(surface, track, value, label, color):
  label_surf = font_main.render(label, True, (255, 255, 255))
  surface.blit(label_surf, (track.x, track.y - 30))
  pct = font_main.render(f'{int(value * 100)}%', True, color)
  surface.blit(pct, (track.right - pct.get_width(), track.y - 30))
  draw.rect(surface, (60, 60, 90), track, border_radius=5)
  filled = Rect(track.x, track.y, int(track.w * value), track.h)
  draw.rect(surface, color, filled, border_radius=5)
  draw.circle(surface, (255, 255, 255), (track.x + int(track.w * value), track.centery), 13)
  draw.circle(surface, color, (track.x + int(track.w * value), track.centery), 13, 3)


# --- ЗБЕРЕЖЕННЯ НАЛАШТУВАНЬ У ФАЙЛ ---
SETTINGS_FILE = 'settings.json'
fullscreen = False  # повноекранний режим
trail_enabled = True  # слід за м'ячем
ball_trail = []  # останні позиції м'яча для сліду


def apply_fullscreen(on):
  """Повний екран у рідному розмірі монітора (з чорними смугами по краях,
  якщо пропорції інші) або повернення у вікно. Помилки не валять гру."""
  global window, fullscreen
  if on:
    attempts = [
        (DESKTOP_SIZE, FULLSCREEN),
        ((WIDTH, HEIGHT), FULLSCREEN),
        (WINDOWED_SIZE, RESIZABLE),
    ]
  else:
    attempts = [(WINDOWED_SIZE, RESIZABLE), ((WIDTH, HEIGHT), 0)]
  for size, flags in attempts:
    try:
      window = display.set_mode(size, flags)
      fullscreen = bool(flags & FULLSCREEN)
      return
    except Exception as err:
      print(f'Режим екрана {size} {flags} не вдався: {err}')
  fullscreen = False  # нічого не вийшло - лишаємось як є


def toggle_fullscreen():
  apply_fullscreen(not fullscreen)
  save_settings()


def save_settings():
  try:
    with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
      json.dump(
          {
              'music_volume': music_volume,
              'sfx_volume': sfx_volume,
              'goal_volume': goal_volume,
              'result_volume': result_volume,
              'sound_enabled': sound_enabled,
              'fullscreen': fullscreen,
              'trail_enabled': trail_enabled,
              'bot_difficulty': bot_difficulty,
              'win_score': win_score_setting,
              'bonuses': bonuses_setting,
              'paddle': current_paddle_index,
              'field': current_field_index,
              'nick_color': nick_color_index,
              'achievements': sorted(unlocked),
              'total_wins': total_wins,
              'total_losses': total_losses,
              'best_rally': best_rally_ever,
              'skin': current_skin_index,
          },
          f,
      )
  except Exception as err:
    print(f'Не вдалося зберегти налаштування: {err}')


def load_settings():
  global music_volume, sfx_volume, sound_enabled, fullscreen
  global goal_volume, result_volume
  global trail_enabled, current_skin_index, ball_image, screen
  global bot_difficulty, win_score_setting, current_paddle_index
  global bonuses_setting
  global paddle_image, bg_image, current_field_index
  global total_wins, total_losses, best_rally_ever, nick_color_index
  try:
    with open(SETTINGS_FILE, encoding='utf-8') as f:
      data = json.load(f)
  except Exception:
    return  # файлу ще немає - лишаємо стандартні значення
  music_volume = max(0.0, min(1.0, float(data.get('music_volume', music_volume))))
  sfx_volume = max(0.0, min(1.0, float(data.get('sfx_volume', sfx_volume))))
  goal_volume = max(0.0, min(1.0, float(data.get('goal_volume', goal_volume))))
  result_volume = max(
      0.0, min(1.0, float(data.get('result_volume', result_volume)))
  )
  sound_enabled = bool(data.get('sound_enabled', sound_enabled))
  trail_enabled = bool(data.get('trail_enabled', trail_enabled))
  fullscreen = bool(data.get('fullscreen', fullscreen))
  if data.get('nick_color') in range(len(NICK_COLORS)):
    nick_color_index = data['nick_color']
  valid_ids = {a[0] for a in ACHIEVEMENTS}
  for aid in data.get('achievements', []):
    if aid in valid_ids:
      unlocked.add(aid)
  if isinstance(data.get('total_wins'), int):
    total_wins = max(0, data['total_wins'])
  if isinstance(data.get('total_losses'), int):
    total_losses = max(0, data['total_losses'])
  if isinstance(data.get('best_rally'), int):
    best_rally_ever = max(0, data['best_rally'])
  if data.get('field') in (0, 1, 2) and field_skins[data['field']]:
    current_field_index = data['field']
    bg_image = field_skins[current_field_index]
  if data.get('paddle') in (0, 1, 2):
    current_paddle_index = data['paddle']
    if paddle_skins[current_paddle_index]:
      paddle_image = paddle_skins[current_paddle_index]
  if isinstance(data.get('bonuses'), bool):
    bonuses_setting = data['bonuses']
  if data.get('win_score') in WIN_SCORE_OPTIONS:
    win_score_setting = data['win_score']
  if data.get('bot_difficulty') in DIFFICULTY_ORDER:
    bot_difficulty = data['bot_difficulty']
  skin = data.get('skin', current_skin_index)
  if isinstance(skin, int) and 0 <= skin < len(ball_skins):
    current_skin_index = skin
    ball_image = load_ball_skin(ball_skins[current_skin_index])
  if fullscreen:
    apply_fullscreen(True)


def draw_toggle(label, is_on, center, hover):
  f = font.Font(None, 48 if hover else 42)
  text = f'{label}: ' + ('УВІМК.' if is_on else 'ВИМК.')
  col = (0, 255, 120) if is_on else (255, 100, 100)
  glow = (0, 60, 40) if is_on else (80, 0, 0)
  return draw_neon_text(screen, text, f, col, center, glow_color=glow)


font_small = font.Font(None, 26)
font_score = font.Font(None, 52)
font_ach_name = font.Font(None, 30)
font_ach_desc = font.Font(None, 22)
font_menu_n = font.Font(None, 46)
font_menu_h = font.Font(None, 54)
WALL_X = WIDTH - 24  # стіна в режимі тренування (як на сервері)


def draw_score_panel(surface, rect, color, nick, value_text, mirrored):
  """Окрема панель гравця: рамка його кольору, нік і рахунок."""
  panel = Surface(rect.size, SRCALPHA)
  draw.rect(panel, (10, 10, 30, 175), panel.get_rect(), border_radius=12)
  surface.blit(panel, rect.topleft)
  draw.rect(surface, color, rect, 3, border_radius=12)

  value = font_score.render(value_text, True, color)
  max_nick_w = rect.w - value.get_width() - 45
  while nick and font_main.size(nick)[0] > max_nick_w:
    nick = nick[:-1]
  nick_s = font_main.render(nick, True, color)
  nick_sh = font_main.render(nick, True, (0, 0, 0))
  value_sh = font_score.render(value_text, True, (0, 0, 0))

  cy = rect.centery
  if not mirrored:
    nick_pos = nick_s.get_rect(midleft=(rect.x + 14, cy))
    value_pos = value.get_rect(midright=(rect.right - 14, cy))
  else:
    nick_pos = nick_s.get_rect(midright=(rect.right - 14, cy))
    value_pos = value.get_rect(midleft=(rect.x + 14, cy))
  surface.blit(nick_sh, (nick_pos.x + 2, nick_pos.y + 2))
  surface.blit(nick_s, nick_pos)
  surface.blit(value_sh, (value_pos.x + 2, value_pos.y + 2))
  surface.blit(value, value_pos)


def draw_training_wall(surface, flash):
  top = TOP_BAR_HEIGHT
  wall = Rect(WALL_X, top, WIDTH - WALL_X, HEIGHT - top)
  draw.rect(surface, (45, 55, 90), wall)
  for wy in range(top + 20, HEIGHT, 40):
    draw.line(surface, (70, 85, 130), (WALL_X, wy), (WIDTH, wy), 2)
  edge = (255, 255, 255) if flash > 0 else (0, 220, 255)
  draw.line(surface, edge, (WALL_X, top), (WALL_X, HEIGHT), 4)


def wrap_text(text, fnt, max_w):
  lines, current = [], ''
  for word in text.split():
    trial = (current + ' ' + word).strip()
    if fnt.size(trial)[0] <= max_w or not current:
      current = trial
    else:
      lines.append(current)
      current = word
  if current:
    lines.append(current)
  return lines


def draw_toast(surface, text, fade):
  w, h = 460, 60
  panel = Surface((w, h), SRCALPHA)
  draw.rect(panel, (20, 15, 40, 235), panel.get_rect(), border_radius=14)
  draw.rect(panel, (255, 215, 0), panel.get_rect(), 3, border_radius=14)
  title = font_small.render('Досягнення розблоковано!', True, (255, 215, 0))
  name = font_main.render(text, True, (255, 255, 255))
  panel.blit(title, title.get_rect(center=(w // 2, 17)))
  panel.blit(name, name.get_rect(center=(w // 2, 42)))
  panel.set_alpha(int(255 * max(0.0, min(1.0, fade))))
  surface.blit(panel, (WIDTH // 2 - w // 2, HEIGHT - h - 40))


# --- БОНУСИ: малювання ---
BONUS_COLORS = {
    'BIG': (0, 255, 120),
    'SMALL': (255, 90, 90),
    'SHIELD': (0, 191, 255),
}
BONUS_LABELS = {
    'BIG': 'БІЛЬША РАКЕТКА',
    'SMALL': 'МЕНША У СУПЕРНИКА',
    'SHIELD': 'ЩИТ',
}
shield_bar = Surface((10, HEIGHT - TOP_BAR_HEIGHT), SRCALPHA)
shield_bar.fill((0, 191, 255, 255))
prev_effects = {}  # ефекти з попереднього кадру (щоб помітити підбирання)
energy_disp = [0.0, 0.0]  # плавно анімована енергія SMASH для смужок
prev_smash = False  # чи був м'яч SMASH-ом у попередньому кадрі
FLASH_FRAMES = 7
flash_timer = 0  # білий спалах екрана при SMASH
flash_surf = Surface((WIDTH, HEIGHT))
flash_surf.fill((255, 255, 255))
mouse_control = False  # True - ракеткою керує мишка
last_mouse_pos = None
last_mouse_sent = None
_paddle_sprite_cache = {}


def get_paddle_sprite(h):
  """Ракетка потрібної висоти (бонуси роблять її більшою або меншою)."""
  if paddle_image is None:
    return None
  cache_key = (id(paddle_image), h)
  sprite = _paddle_sprite_cache.get(cache_key)
  if sprite is None:
    if h == 130:
      sprite = paddle_image
    else:
      sprite = transform.smoothscale(paddle_image, (45, h))
    _paddle_sprite_cache[cache_key] = sprite
  return sprite


def draw_bonus_item(surface, bn):
  """Бонус на полі: світна кулька зі значком, пульсує і мигає перед зникненням."""
  col = BONUS_COLORS.get(bn['type'], (255, 255, 255))
  if bn['ttl'] < 3 and int(bn['ttl'] * 6) % 2 == 0:
    return
  r = int(24 + 3 * py_math.sin(py_time.time() * 6))
  cx, cy = int(bn['x']), int(bn['y'])
  glow = Surface((r * 4, r * 4), SRCALPHA)
  draw.circle(glow, (*col, 70), (r * 2, r * 2), r * 2)
  draw.circle(glow, (*col, 120), (r * 2, r * 2), int(r * 1.5))
  surface.blit(glow, (cx - r * 2, cy - r * 2))
  draw.circle(surface, (20, 20, 40), (cx, cy), r)
  draw.circle(surface, col, (cx, cy), r, 4)
  kind = bn['type']
  if kind == 'BIG':  # стрілки в різні боки
    draw.polygon(surface, col, [(cx, cy - 14), (cx - 8, cy - 4), (cx + 8, cy - 4)])
    draw.polygon(surface, col, [(cx, cy + 14), (cx - 8, cy + 4), (cx + 8, cy + 4)])
  elif kind == 'SMALL':  # стрілки одна до одної
    draw.polygon(surface, col, [(cx, cy - 4), (cx - 8, cy - 14), (cx + 8, cy - 14)])
    draw.polygon(surface, col, [(cx, cy + 4), (cx - 8, cy + 14), (cx + 8, cy + 14)])
  else:  # щит
    pts = [(cx - 9, cy - 11), (cx + 9, cy - 11), (cx + 9, cy + 2), (cx, cy + 13), (cx - 9, cy + 2)]
    draw.polygon(surface, col, pts)
  text = BONUS_LABELS.get(kind, '')
  label = font_small.render(text, True, (255, 255, 255))
  shadow = font_small.render(text, True, (0, 0, 0))
  pos = label.get_rect(center=(cx, cy + r + 14))
  surface.blit(shadow, (pos.x + 1, pos.y + 1))
  surface.blit(label, pos)


def draw_skin_rows(labels, previews, previews_big, active_index, mouse_xy):
  """Малює рядки 'рамка з превʼю зліва + текст' і повертає зони для кліків."""
  hit_rects = []
  for i, label in enumerate(labels):
    text_surf = font_main.render(label, True, (255, 255, 255))
    text_rect = text_surf.get_rect(center=(WIDTH // 2, 170 + 70 * i))
    screen.blit(text_surf, text_rect)

    base_box = Rect(0, 0, PREVIEW_SIZE + 12, PREVIEW_SIZE + 12)
    base_box.midright = (text_rect.left - 25, text_rect.centery)
    hit_rect = text_rect.union(base_box)
    hovered = hit_rect.collidepoint(mouse_xy)

    scale = HOVER_SCALE if hovered else 1.0
    box_size = int((PREVIEW_SIZE + 12) * scale)
    box = Rect(0, 0, box_size, box_size)
    box.center = base_box.center

    draw.rect(screen, (35, 30, 60), box, border_radius=8)
    draw.rect(
        screen,
        SKIN_COLORS[i],
        box,
        5 if i == active_index else 3,
        border_radius=8,
    )
    icon = previews_big[i] if hovered else previews[i]
    screen.blit(icon, icon.get_rect(center=box.center))
    hit_rects.append(hit_rect)
  return hit_rects

# --- ЕФЕКТИ: іскри при ударі та напис "ГОЛ!" ---
particles = []  # кожна: [x, y, vx, vy, життя, макс_життя, колір, розмір]
last_scores = None  # попередній рахунок, щоб помітити гол
prev_rally = 0  # серія в попередньому кадрі (для промаху в тренуванні)
goal_timer = 0  # скільки кадрів ще показувати напис про гол
goal_text = ''
goal_color = (255, 255, 255)
GOAL_FRAMES = 70

# --- ЕФЕКТИ М'ЯЧА: обертання, аура від швидкості, тряска екрана ---
ball_angle = 0.0  # кут обертання м'яча
shake_timer = 0  # скільки кадрів ще трясти екран
shake_total = 1
shake_amp = 0
MIN_SPEED, MAX_SPEED = 5.0, 16.0  # діапазон швидкості м'яча (як на сервері)


def speed_color(t):
  """t від 0 (повільно) до 1 (максимум): блакитний -> жовтий -> червоний."""
  if t < 0.5:
    k = t / 0.5
    return (int(0 + 255 * k), int(191 + 24 * k), int(255 - 255 * k))
  k = (t - 0.5) / 0.5
  return (255, int(215 - 140 * k), int(0 + 40 * k))


# --- НЕОНОВА АРЕНА: зірки, центральна лінія, світіння ракеток ---
# Перемикачі (True - показувати, False - вимкнено)
SHOW_CENTER_LINE = False  # пунктир по центру поля
SHOW_PADDLE_GLOW = False  # світіння навколо ракеток
SHOW_STARS = False  # світлячки на фоні
stars = [
    [
        py_random.uniform(0, WIDTH),
        py_random.uniform(TOP_BAR_HEIGHT, HEIGHT),
        py_random.uniform(0.3, 1.0),
        py_random.choice([1, 2, 2, 3]),
    ]
    for _ in range(45)
]


def update_and_draw_stars(surface, speed_t, frozen):
  """Світлячки пливуть угору, а чим швидший м'яч - тим швидше вони летять."""
  for st in stars:
    if not frozen:
      st[1] -= (0.4 + 2.5 * speed_t) * st[2]
      if st[1] < TOP_BAR_HEIGHT:
        st[1] = HEIGHT
        st[0] = py_random.uniform(0, WIDTH)
    b = int(110 + 120 * st[2])
    draw.circle(surface, (b // 2, b, b), (int(st[0]), int(st[1])), st[3])


def draw_center_line(surface, speed_t):
  """Пунктирна неонова лінія по центру, пульсує і міняє колір зі швидкістю."""
  pulse = 0.55 + 0.45 * py_math.sin(py_time.time() * 3)
  base = speed_color(speed_t)
  col = tuple(int(c * pulse) for c in base)
  y = TOP_BAR_HEIGHT + 8
  while y < HEIGHT - 10:
    draw.line(surface, col, (WIDTH // 2, y), (WIDTH // 2, y + 18), 3)
    y += 34


PADDLE_GLOW_PAD = 14


def make_paddle_glow(color):
  w = 45 + 2 * PADDLE_GLOW_PAD
  h = 130 + 2 * PADDLE_GLOW_PAD
  glow = Surface((w, h), SRCALPHA)
  for i in range(PADDLE_GLOW_PAD):
    alpha = int(170 * (i + 1) / PADDLE_GLOW_PAD)
    draw.rect(
        glow,
        (*color, alpha),
        Rect(i, i, w - 2 * i, h - 2 * i),
        2,
        border_radius=14,
    )
  return glow


paddle_glows = [make_paddle_glow((0, 255, 200)), make_paddle_glow((255, 60, 220))]
hit_flash = [0, 0]  # скільки кадрів ще яскраво світиться ракетка після удару


def draw_ball_aura(surface, cx, cy, t):
  """Світіння навколо м'яча - тим більше й червоніше, чим він швидший."""
  color = speed_color(t)
  glow_r = BALL_RADIUS + 6 + int(16 * t)
  glow = Surface((glow_r * 2, glow_r * 2), SRCALPHA)
  steps = 6
  for i in range(steps):
    r = glow_r - i * (glow_r - BALL_RADIUS + 4) // steps
    alpha = int((30 + 60 * t) * (i + 1) / steps)
    draw.circle(glow, (*color, alpha), (glow_r, glow_r), max(1, r))
  surface.blit(glow, (int(cx) - glow_r, int(cy) - glow_r))


def spawn_burst(x, y, color, count=14, speed=6.0):
  for _ in range(count):
    angle = py_random.uniform(0, 2 * py_math.pi)
    sp = py_random.uniform(1.5, speed)
    life = py_random.randint(18, 34)
    particles.append([
        x,
        y,
        py_math.cos(angle) * sp,
        py_math.sin(angle) * sp,
        life,
        life,
        color,
        py_random.randint(3, 6),
    ])


def update_and_draw_particles(surface, frozen):
  alive = []
  for p in particles:
    if not frozen:
      p[0] += p[2]
      p[1] += p[3]
      p[2] *= 0.97
      p[3] *= 0.97
      p[4] -= 1
    if p[4] > 0:
      fade = p[4] / p[5]
      r = max(1, int(p[7] * fade))
      dot = Surface((r * 2, r * 2), SRCALPHA)
      draw.circle(dot, (*p[6], int(255 * fade)), (r, r), r)
      surface.blit(dot, (int(p[0]) - r, int(p[1]) - r))
      alive.append(p)
  particles[:] = alive



def send_ready_message():
  """Надсилає серверу режим, налаштування, колір, нік і готовність."""
  try:
    if client and connected_to_server:
      mode = {'bot': 'BOT', 'train': 'TRAIN'}.get(game_mode, 'PVP')
      cr, cg, cb = NICK_COLORS[nick_color_index]
      client.send(
          f'MODE:{mode}\nDIFF:{bot_difficulty}\nSCORE:{win_score_setting}\n'
          f'BONUS:{1 if bonuses_setting else 0}\n'
          f'COLOR:{cr},{cg},{cb}\nNICK:{player_nickname}\nREADY\n'.encode()
      )
  except Exception:
    pass


def start_match():
  """Підтверджує нік і просить сервер почати гру у вибраному режимі."""
  global current_state, is_ready, game_state, you_winner
  global last_scores, goal_timer, prev_rally, prev_effects, mouse_control
  current_state = STATE_GAME
  is_ready = True
  game_state = {}
  you_winner = None
  ball_trail.clear()
  particles.clear()
  last_scores = None
  goal_timer = 0
  prev_rally = 0
  prev_effects = {}
  mouse_control = False  # на старті - клавіатура, мишка вмикається рухом
  send_ready_message()


def on_reconnect():
  """Після розриву зв'язку знову просимо сервер почати гру."""
  global game_state
  if current_state == STATE_GAME and is_ready:
    game_state = {}
    send_ready_message()


reconnect_hook = on_reconnect


def leave_match():
  """Вихід з гри в меню (серверу повідомляємо, щоб він скинув матч)."""
  global current_state, is_ready
  current_state = STATE_MENU
  is_ready = False
  if win_sound:
    win_sound.stop()
  if fail_sound:
    fail_sound.stop()
  if gool_sound:
    gool_sound.stop()
  try:
    if client:
      client.send(b'LEAVE\n')
  except Exception:
    pass


load_settings()
apply_volumes()

last_hit_time = 0
running = True
you_winner = None

while running:
  mouse_pos = logical_pos(mouse.get_pos())

  for e in event.get():
    if e.type == QUIT:
      running = False

    if e.type == KEYDOWN:
      if current_state == STATE_NICKNAME:
        if e.key == K_BACKSPACE:
          player_nickname = player_nickname[:-1]
        elif e.key in (K_RETURN, K_KP_ENTER):
          if player_nickname.strip():
            start_match()
        else:
          if e.unicode and e.unicode.isprintable() and len(player_nickname) < 12:
            player_nickname += e.unicode

      elif current_state in (STATE_SETTINGS, STATE_ACHIEVEMENTS):
        if e.key == K_ESCAPE:
          current_state = STATE_MENU

      elif current_state == STATE_GAME:
        if e.key == K_SPACE:
          try:
            client.send(b'SMASH\n')  # суперудар (коли енергія повна)
          except Exception:
            pass
        if e.key == K_v:
          try:
            client.send(b'PAUSE\n')  # пауза / продовження
          except Exception:
            pass
        if e.key == K_k:
          try:
            if game_state.get('winner') is not None:
              client.send(b'REMATCH\n')  # кінець матчу - «Ще раз»
            else:
              client.send(b'RESTART\n')  # посеред гри - перезапуск
              you_winner = None
          except Exception:
            pass
        if e.key == K_ESCAPE:
          leave_match()

    if e.type == VIDEORESIZE and 'WINDOWRESIZED' not in globals():
      window = display.set_mode((e.w, e.h), RESIZABLE)  # pygame 1.x

    if e.type == KEYDOWN and e.key == K_F11:
      toggle_fullscreen()  # F11 - повний екран у будь-який момент

    if e.type == MOUSEBUTTONUP:
      # прев'ю звуку, коли відпустили повзунок
      if dragging_slider == 'sfx' and bounce_sound:
        bounce_sound.play()
      elif dragging_slider == 'goal' and gool_sound:
        gool_sound.play()
      elif dragging_slider == 'result' and win_sound:
        win_sound.play()
      if dragging_slider:
        save_settings()
      dragging_slider = None

    if e.type == MOUSEBUTTONDOWN:
      if current_state == STATE_MENU:
        for item_id, item_rect in menu_rects.items():
          if not item_rect.collidepoint(logical_pos(e.pos)):
            continue
          if item_id in ('pvp', 'bot', 'train'):
            game_mode = item_id
            current_state = STATE_NICKNAME
          elif item_id == 'shop':
            current_state = STATE_SHOP
          elif item_id == 'settings':
            current_state = STATE_SETTINGS
          elif item_id == 'ach':
            current_state = STATE_ACHIEVEMENTS
          elif item_id == 'exit':
            running = False
          break

      elif current_state == STATE_NICKNAME:
        if btn_confirm_nick.collidepoint(logical_pos(e.pos)):
          if player_nickname.strip():
            start_match()
        elif btn_bonus_toggle.collidepoint(logical_pos(e.pos)):
          bonuses_setting = not bonuses_setting
          save_settings()
        else:
          for ci, crect in enumerate(nick_color_rects):
            if crect.collidepoint(logical_pos(e.pos)):
              nick_color_index = ci
              save_settings()
              break

      elif current_state == STATE_ACHIEVEMENTS:
        if btn_back_ach.collidepoint(logical_pos(e.pos)):
          current_state = STATE_MENU

      elif current_state == STATE_SETTINGS:
        if btn_back_settings.collidepoint(logical_pos(e.pos)):
          current_state = STATE_MENU
        elif MUSIC_TRACK.inflate(30, 40).collidepoint(logical_pos(e.pos)):
          dragging_slider = 'music'
        elif SFX_TRACK.inflate(30, 40).collidepoint(logical_pos(e.pos)):
          dragging_slider = 'sfx'
        elif GOAL_TRACK.inflate(30, 40).collidepoint(logical_pos(e.pos)):
          dragging_slider = 'goal'
        elif RESULT_TRACK.inflate(30, 40).collidepoint(logical_pos(e.pos)):
          dragging_slider = 'result'
        elif btn_sound_toggle.collidepoint(logical_pos(e.pos)):
          sound_enabled = not sound_enabled
          apply_volumes()
          save_settings()
        elif btn_fullscreen.collidepoint(logical_pos(e.pos)):
          toggle_fullscreen()
        elif btn_trail.collidepoint(logical_pos(e.pos)):
          trail_enabled = not trail_enabled
          ball_trail.clear()
          save_settings()
        elif btn_difficulty.collidepoint(logical_pos(e.pos)):
          idx = DIFFICULTY_ORDER.index(bot_difficulty)
          bot_difficulty = DIFFICULTY_ORDER[(idx + 1) % len(DIFFICULTY_ORDER)]
          save_settings()
        elif btn_win_score.collidepoint(logical_pos(e.pos)):
          idx = WIN_SCORE_OPTIONS.index(win_score_setting)
          win_score_setting = WIN_SCORE_OPTIONS[(idx + 1) % len(WIN_SCORE_OPTIONS)]
          save_settings()

      elif current_state == STATE_GAME:
        if e.button == 3:
          try:
            client.send(b'SMASH\n')  # права кнопка миші - теж SMASH
          except Exception:
            pass
        if (
            game_state.get('winner') is not None
            and btn_rematch.collidepoint(logical_pos(e.pos))
            and my_id not in (game_state.get('rematch') or [])
        ):
          try:
            client.send(b'REMATCH\n')
          except Exception:
            pass

      elif current_state == STATE_FIELD_SHOP:
        if btn_back_field.collidepoint(logical_pos(e.pos)):
          current_state = STATE_PADDLE_SHOP
        else:
          for fi, frect in enumerate(field_rects):
            if frect.collidepoint(logical_pos(e.pos)) and field_skins[fi]:
              current_field_index = fi
              bg_image = field_skins[fi]
              save_settings()
              break

      elif current_state == STATE_PADDLE_SHOP:
        if btn_back_paddle.collidepoint(logical_pos(e.pos)):
          current_state = STATE_SHOP
        elif btn_field_shop.collidepoint(logical_pos(e.pos)):
          current_state = STATE_FIELD_SHOP
        else:
          for pi, prect in enumerate(paddle_rects):
            if prect.collidepoint(logical_pos(e.pos)):
              current_paddle_index = pi
              paddle_image = paddle_skins[pi]
              save_settings()
              break

      elif current_state == STATE_SHOP:
        if btn_paddle_shop.collidepoint(logical_pos(e.pos)):
          current_state = STATE_PADDLE_SHOP
        elif btn_back.collidepoint(logical_pos(e.pos)):
          current_state = STATE_MENU
        elif btn_skin1.collidepoint(logical_pos(e.pos)):
          current_skin_index = 0
          ball_image = load_ball_skin(ball_skins[current_skin_index])
          save_settings()
        elif btn_skin2.collidepoint(logical_pos(e.pos)):
          current_skin_index = 1
          ball_image = load_ball_skin(ball_skins[current_skin_index])
          save_settings()
        elif btn_skin3.collidepoint(logical_pos(e.pos)):
          current_skin_index = 2
          ball_image = load_ball_skin(ball_skins[current_skin_index])
          save_settings()

  # --- ВІДМАЛЬОВУВАННЯ ЕКРАНІВ ---

  # 1. ГОЛОВНЕ МЕНЮ
  if current_state == STATE_MENU:
    if menu_bg_image:
      screen.blit(menu_bg_image, (0, 0))
    else:
      screen.fill((20, 20, 40))

    draw_neon_text(
        screen,
        'CYBER PONG',
        font_win,
        (0, 255, 180),
        (WIDTH // 2, 100),
        (0, 50, 80),
    )

    menu_items = [
        ('pvp', 'Грати (2 гравці)'),
        ('bot', 'Грати з ботом'),
        ('train', 'Тренування'),
        ('shop', 'Магазин'),
        ('settings', 'Налаштування'),
        ('ach', 'Досягнення'),
        ('exit', 'Вийти'),
    ]
    for idx, (item_id, label) in enumerate(menu_items):
      prev_rect = menu_rects.get(item_id, Rect(0, 0, 0, 0))
      hovered_item = prev_rect.collidepoint(mouse_pos)
      if item_id == 'exit':
        col_item = (255, 100, 100) if hovered_item else (255, 255, 255)
        glow_item = (120, 0, 0) if hovered_item else (80, 0, 0)
      else:
        col_item = (255, 255, 0) if hovered_item else (255, 255, 255)
        glow_item = (120, 120, 0) if hovered_item else (0, 100, 50)
      menu_rects[item_id] = draw_neon_text(
          screen,
          label,
          font_menu_h if hovered_item else font_menu_n,
          col_item,
          (WIDTH // 2, 185 + 55 * idx),
          glow_color=glow_item,
      )

    # Загальна статистика гравця внизу меню
    draw_neon_text(
        screen,
        f'Перемог: {total_wins}   |   Поразок: {total_losses}   |   Рекорд серії: {best_rally_ever}',
        font_small,
        (220, 220, 220),
        (WIDTH // 2, HEIGHT - 22),
        glow_color=(0, 0, 0),
    )

  # 1.5 ВІКНО ВВЕДЕННЯ НІКНЕЙМУ
  elif current_state == STATE_NICKNAME:
    if menu_bg_image:
      screen.blit(menu_bg_image, (0, 0))
    else:
      screen.fill((20, 20, 40))

    draw_neon_text(
        screen,
        'ВВЕДИ СВІЙ НІК',
        font_win,
        (0, 255, 180),
        (WIDTH // 2, 140),
        (0, 50, 80),
    )

    box_rect = Rect(WIDTH // 2 - 200, HEIGHT // 2 - 40, 400, 60)
    draw.rect(screen, (30, 30, 60), box_rect)
    draw.rect(screen, (0, 255, 180), box_rect, 3)

    nick_surface = font_main.render(
        player_nickname + '_', True, NICK_COLORS[nick_color_index]
    )
    screen.blit(nick_surface, (box_rect.x + 15, box_rect.y + 15))

    # Вибір кольору ніка
    label_surf = font_small.render('Колір ніка:', True, (220, 220, 220))
    screen.blit(label_surf, label_surf.get_rect(center=(WIDTH // 2, 345)))
    nick_color_rects = []
    palette_w = len(NICK_COLORS) * 36 + (len(NICK_COLORS) - 1) * 12
    palette_x = WIDTH // 2 - palette_w // 2
    for ci, ccol in enumerate(NICK_COLORS):
      crect = Rect(palette_x + ci * 48, 365, 36, 36)
      nick_color_rects.append(crect)
      draw.rect(screen, ccol, crect, border_radius=8)
      if ci == nick_color_index:
        draw.rect(screen, (255, 255, 255), crect.inflate(10, 10), 3, border_radius=10)

    btn_bonus_toggle = draw_toggle(
        'Бонуси',
        bonuses_setting,
        (WIDTH // 2, 435),
        btn_bonus_toggle.collidepoint(mouse_pos),
    )
    draw_neon_text(
        screen,
        'Керування: W / S або мишка | SMASH: пробіл або права кнопка',
        font_small,
        (200, 200, 200),
        (WIDTH // 2, 548),
        glow_color=(0, 0, 0),
    )

    hover_conf = btn_confirm_nick.collidepoint(mouse_pos)
    f_conf = font.Font(None, 52 if hover_conf else 44)
    col_conf = (255, 255, 0) if hover_conf else (255, 255, 255)
    glow_conf = (120, 120, 0) if hover_conf else (0, 100, 50)
    btn_confirm_nick = draw_neon_text(
        screen,
        'Готово',
        f_conf,
        col_conf,
        (WIDTH // 2, 495),
        glow_color=glow_conf,
    )

  # 2. МАГАЗИН СКІНІВ
  elif current_state == STATE_SHOP:
    if shop_bg:
      screen.blit(shop_bg, (0, 0))
      screen.blit(shop_overlay, (0, 0))
    else:
      screen.fill((20, 15, 35))

    draw_neon_text(
        screen,
        "МАГАЗИН М'ЯЧІВ",
        font_win,
        (255, 215, 0),
        (WIDTH // 2, 70),
        (80, 50, 0),
    )

    text_s1 = font_main.render('Скін 1 (Класика)', True, (255, 255, 255))
    text_s2 = font_main.render('Скін 2 (Кастом)', True, (255, 255, 255))
    text_s3 = font_main.render('Скін 3 (Особливий)', True, (255, 255, 255))

    btn_skin1 = text_s1.get_rect(center=(WIDTH // 2, 170))
    btn_skin2 = text_s2.get_rect(center=(WIDTH // 2, 240))
    btn_skin3 = text_s3.get_rect(center=(WIDTH // 2, 310))

    skin_texts = [text_s1, text_s2, text_s3]
    skin_rects = [btn_skin1, btn_skin2, btn_skin3]

    for i in range(3):
      text_rect = skin_rects[i]
      screen.blit(skin_texts[i], text_rect)

      # Базова квадратна рамка з м'ячиком ЗЛІВА від тексту скіна
      base_box = Rect(0, 0, PREVIEW_SIZE + 12, PREVIEW_SIZE + 12)
      base_box.midright = (text_rect.left - 25, text_rect.centery)

      # Зона наведення (не змінюється, щоб не мерехтіло)
      hit_rect = text_rect.union(base_box)
      hovered = hit_rect.collidepoint(mouse_pos)

      # Збільшення при наведенні курсора
      scale = HOVER_SCALE if hovered else 1.0
      box_size = int((PREVIEW_SIZE + 12) * scale)
      box = Rect(0, 0, box_size, box_size)
      box.center = base_box.center

      draw.rect(screen, (35, 30, 60), box, border_radius=8)
      is_active = i == current_skin_index
      border_w = 5 if is_active else 3
      draw.rect(screen, SKIN_COLORS[i], box, border_w, border_radius=8)

      icon = skin_previews_big[i] if hovered else skin_previews[i]
      screen.blit(icon, icon.get_rect(center=box.center))

      skin_rects[i] = hit_rect

    btn_skin1, btn_skin2, btn_skin3 = skin_rects

    active_text = font_main.render(
        f'Активний скін: #{current_skin_index + 1}', True, (0, 255, 120)
    )
    screen.blit(active_text, active_text.get_rect(center=(WIDTH // 2, 400)))

    hover_ps = btn_paddle_shop.collidepoint(mouse_pos)
    f_ps = font.Font(None, 48 if hover_ps else 42)
    btn_paddle_shop = draw_neon_text(
        screen,
        'Магазин ракеток ->',
        f_ps,
        (255, 255, 0) if hover_ps else (255, 215, 0),
        (WIDTH // 2, 455),
        glow_color=(80, 50, 0),
    )

    hover_back = btn_back.collidepoint(mouse_pos)
    f_back = font.Font(None, 44 if hover_back else 36)
    col_back = (0, 255, 255) if hover_back else (200, 200, 200)
    glow_back = (0, 100, 100) if hover_back else (50, 50, 50)
    btn_back = draw_neon_text(
        screen,
        '<- Назад у меню',
        f_back,
        col_back,
        (WIDTH // 2, 530),
        glow_color=glow_back,
    )

  # 2.2 МАГАЗИН РАКЕТОК
  elif current_state == STATE_PADDLE_SHOP:
    if shop_bg:
      screen.blit(shop_bg, (0, 0))
      screen.blit(shop_overlay, (0, 0))
    else:
      screen.fill((20, 15, 35))

    draw_neon_text(
        screen,
        'МАГАЗИН РАКЕТОК',
        font_win,
        (255, 215, 0),
        (WIDTH // 2, 70),
        (80, 50, 0),
    )

    paddle_rects = draw_skin_rows(
        [
            'Ракетка 1 (Класика)',
            'Ракетка 2 (Тенісна)',
            'Ракетка 3 (Бадмінтонна)',
        ],
        paddle_previews,
        paddle_previews_big,
        current_paddle_index,
        mouse_pos,
    )

    active_text = font_main.render(
        f'Активна ракетка: #{current_paddle_index + 1}', True, (0, 255, 120)
    )
    screen.blit(active_text, active_text.get_rect(center=(WIDTH // 2, 400)))

    hover_fs = btn_field_shop.collidepoint(mouse_pos)
    f_fs = font.Font(None, 48 if hover_fs else 42)
    btn_field_shop = draw_neon_text(
        screen,
        'Магазин полів ->',
        f_fs,
        (255, 255, 0) if hover_fs else (255, 215, 0),
        (WIDTH // 2, 445),
        glow_color=(80, 50, 0),
    )

    hover_bp = btn_back_paddle.collidepoint(mouse_pos)
    f_bp = font.Font(None, 44 if hover_bp else 36)
    btn_back_paddle = draw_neon_text(
        screen,
        '<- Назад у магазин м\'ячів',
        f_bp,
        (0, 255, 255) if hover_bp else (200, 200, 200),
        (WIDTH // 2, 530),
        glow_color=(0, 100, 100) if hover_bp else (50, 50, 50),
    )

  # 2.25 МАГАЗИН ПОЛІВ
  elif current_state == STATE_FIELD_SHOP:
    if shop_bg:
      screen.blit(shop_bg, (0, 0))
      screen.blit(shop_overlay, (0, 0))
    else:
      screen.fill((20, 15, 35))

    draw_neon_text(
        screen,
        'МАГАЗИН ПОЛІВ',
        font_win,
        (255, 215, 0),
        (WIDTH // 2, 70),
        (80, 50, 0),
    )

    field_rects = draw_skin_rows(
        ['Поле 1 (Класика)', 'Поле 2 (Особливе)', 'Поле 3 (Секретне)'],
        field_previews,
        field_previews_big,
        current_field_index,
        mouse_pos,
    )

    active_text = font_main.render(
        f'Активне поле: #{current_field_index + 1}', True, (0, 255, 120)
    )
    screen.blit(active_text, active_text.get_rect(center=(WIDTH // 2, 400)))

    hover_bf = btn_back_field.collidepoint(mouse_pos)
    f_bf = font.Font(None, 44 if hover_bf else 36)
    btn_back_field = draw_neon_text(
        screen,
        '<- Назад у магазин ракеток',
        f_bf,
        (0, 255, 255) if hover_bf else (200, 200, 200),
        (WIDTH // 2, 480),
        glow_color=(0, 100, 100) if hover_bf else (50, 50, 50),
    )

  # 2.3 ДОСЯГНЕННЯ
  elif current_state == STATE_ACHIEVEMENTS:
    if shop_bg:
      screen.blit(shop_bg, (0, 0))
      screen.blit(shop_overlay, (0, 0))
    else:
      screen.fill((20, 15, 35))

    draw_neon_text(
        screen, 'ДОСЯГНЕННЯ', font_win, (255, 215, 0), (WIDTH // 2, 55), (80, 50, 0)
    )
    draw_neon_text(
        screen,
        f'Відкрито: {len(unlocked)} / {len(ACHIEVEMENTS)}',
        font_main,
        (220, 220, 220),
        (WIDTH // 2, 105),
        glow_color=(0, 0, 0),
    )

    for ai, (aid, aname, adesc) in enumerate(ACHIEVEMENTS):
      col_i, row_i = ai % 2, ai // 2
      prect = Rect(20 + col_i * 390, 135 + row_i * 94, 370, 84)
      done = aid in unlocked
      bg_panel = Surface(prect.size, SRCALPHA)
      draw.rect(bg_panel, (10, 10, 30, 190), bg_panel.get_rect(), border_radius=12)
      screen.blit(bg_panel, prect.topleft)
      border_col = (255, 215, 0) if done else (90, 90, 110)
      draw.rect(screen, border_col, prect, 3, border_radius=12)

      name_col = (255, 215, 0) if done else (150, 150, 165)
      desc_col = (235, 235, 235) if done else (120, 120, 135)
      screen.blit(font_ach_name.render(aname, True, name_col), (prect.x + 14, prect.y + 10))
      for li, line_text in enumerate(wrap_text(adesc, font_ach_desc, 280)[:2]):
        screen.blit(
            font_ach_desc.render(line_text, True, desc_col),
            (prect.x + 14, prect.y + 42 + li * 20),
        )

      # значок справа: галочка або замок (малюємо фігурами)
      icon_c = (prect.right - 36, prect.centery)
      if done:
        draw.circle(screen, (0, 200, 100), icon_c, 20)
        draw.lines(
            screen,
            (255, 255, 255),
            False,
            [(icon_c[0] - 9, icon_c[1]), (icon_c[0] - 2, icon_c[1] + 8), (icon_c[0] + 10, icon_c[1] - 8)],
            4,
        )
      else:
        draw.circle(screen, (70, 70, 90), icon_c, 20)
        body = Rect(icon_c[0] - 8, icon_c[1] - 2, 16, 12)
        draw.rect(screen, (170, 170, 190), body, border_radius=3)
        draw.arc(screen, (170, 170, 190), Rect(icon_c[0] - 6, icon_c[1] - 12, 12, 16), 0, 3.14159, 3)

    hover_ba = btn_back_ach.collidepoint(mouse_pos)
    btn_back_ach = draw_neon_text(
        screen,
        '<- Назад у меню',
        font.Font(None, 44 if hover_ba else 36),
        (0, 255, 255) if hover_ba else (200, 200, 200),
        (WIDTH // 2, 555),
        glow_color=(0, 100, 100) if hover_ba else (50, 50, 50),
    )

  # 2.5 НАЛАШТУВАННЯ
  elif current_state == STATE_SETTINGS:
    if menu_bg_image:
      screen.blit(menu_bg_image, (0, 0))
    else:
      screen.fill((20, 15, 35))
    screen.blit(settings_overlay, (0, 0))

    draw_neon_text(
        screen,
        'НАЛАШТУВАННЯ',
        font_win,
        (0, 255, 180),
        (WIDTH // 2, 55),
        (0, 50, 80),
    )

    # Перетягування повзунків
    if dragging_slider and mouse.get_pressed()[0]:
      drag_track = {
          'music': MUSIC_TRACK,
          'sfx': SFX_TRACK,
          'goal': GOAL_TRACK,
          'result': RESULT_TRACK,
      }[dragging_slider]
      t = (mouse_pos[0] - drag_track.x) / drag_track.w
      t = max(0.0, min(1.0, t))
      if dragging_slider == 'music':
        music_volume = t
      elif dragging_slider == 'sfx':
        sfx_volume = t
      elif dragging_slider == 'goal':
        goal_volume = t
      else:
        result_volume = t
      apply_volumes()

    draw_slider(screen, MUSIC_TRACK, music_volume, 'Музика', (0, 255, 180))
    draw_slider(screen, SFX_TRACK, sfx_volume, 'Звук ударів', (255, 215, 0))
    draw_slider(screen, GOAL_TRACK, goal_volume, 'Звук гола', (255, 127, 80))
    draw_slider(
        screen, RESULT_TRACK, result_volume, 'Перемога / поразка', (180, 120, 255)
    )

    hover_snd = btn_sound_toggle.collidepoint(mouse_pos)
    f_snd = font.Font(None, 48 if hover_snd else 42)
    snd_text = 'Звук: УВІМК.' if sound_enabled else 'Звук: ВИМК.'
    snd_col = (0, 255, 120) if sound_enabled else (255, 100, 100)
    btn_sound_toggle = draw_neon_text(
        screen,
        snd_text,
        f_snd,
        snd_col,
        (WIDTH // 2, 375),
        glow_color=(0, 60, 40) if sound_enabled else (80, 0, 0),
    )

    btn_fullscreen = draw_toggle(
        'Повний екран',
        fullscreen,
        (WIDTH // 2, 417),
        btn_fullscreen.collidepoint(mouse_pos),
    )
    btn_trail = draw_toggle(
        "Слід за м'ячем",
        trail_enabled,
        (WIDTH // 2, 459),
        btn_trail.collidepoint(mouse_pos),
    )

    hover_diff = btn_difficulty.collidepoint(mouse_pos)
    f_diff = font.Font(None, 48 if hover_diff else 42)
    btn_difficulty = draw_neon_text(
        screen,
        f'Складність бота: {DIFFICULTY_NAMES[bot_difficulty]}',
        f_diff,
        DIFFICULTY_COLORS[bot_difficulty],
        (WIDTH // 2, 501),
        glow_color=(40, 40, 40),
    )

    hover_ws = btn_win_score.collidepoint(mouse_pos)
    f_ws = font.Font(None, 48 if hover_ws else 42)
    btn_win_score = draw_neon_text(
        screen,
        f'Гра до очок: {win_score_setting}',
        f_ws,
        (0, 220, 255),
        (WIDTH // 2, 543),
        glow_color=(0, 40, 60),
    )

    hover_bs = btn_back_settings.collidepoint(mouse_pos)
    f_bs = font.Font(None, 44 if hover_bs else 36)
    btn_back_settings = draw_neon_text(
        screen,
        '<- Назад у меню',
        f_bs,
        (0, 255, 255) if hover_bs else (200, 200, 200),
        (WIDTH // 2, 582),
        glow_color=(0, 100, 100) if hover_bs else (50, 50, 50),
    )

  # 3. ІГРОВИЙ ПРОЦЕС
  elif current_state == STATE_GAME:
    if bg_image:
      screen.blit(bg_image, (0, 0))
    else:
      screen.fill((0, 100, 0))

    if not connected_to_server:
      draw_neon_text(
          screen,
          'Підключення до сервера...',
          font_main,
          (0, 255, 0),
          (WIDTH // 2, HEIGHT // 2),
      )
      draw_neon_text(
          screen,
          'ESC - меню',
          font_small,
          (200, 200, 200),
          (WIDTH // 2, HEIGHT // 2 + 40),
          glow_color=(0, 0, 0),
      )

    elif not is_ready:
      draw_neon_text(
          screen,
          'Очікування готовності...',
          font_main,
          (0, 255, 0),
          (WIDTH // 2, HEIGHT // 2),
      )

    elif 'countdown' in game_state and game_state['countdown'] > 0:
      you_winner = None
      draw_neon_text(
          screen,
          str(game_state['countdown']),
          font_win,
          (0, 255, 255),
          (WIDTH // 2, HEIGHT // 2),
      )

    elif 'winner' in game_state and game_state['winner'] is not None:
      if you_winner is None:
        you_winner = game_state['winner'] == my_id
        # Записуємо результат у загальну статистику
        if you_winner:
          total_wins += 1
        else:
          total_losses += 1
        best_rally_ever = max(
            best_rally_ever, (game_state.get('stats') or {}).get('max_rally', 0)
        )
        if you_winner:
          unlock('first_win')
          if total_wins >= 10:
            unlock('wins10')
          if game_state['scores'][1 - my_id] == 0:
            unlock('shutout')
          if game_mode == 'bot' and bot_difficulty == 'HARD':
            unlock('hard_win')
        save_settings()
        if you_winner and win_sound:
          win_sound.play()  # фанфари, коли ти переміг
        elif not you_winner and fail_sound:
          fail_sound.play()  # звук поразки
      text = 'Ти переміг!' if you_winner else 'Пощастить наступного разу!'
      draw_neon_text(
          screen,
          text,
          font_win,
          (0, 255, 0),
          (WIDTH // 2, HEIGHT // 2 - 80),
      )

      # Кнопка «Ще раз» (у грі на двох потрібно, щоб натиснули обидва)
      votes_now = game_state.get('rematch') or []
      i_voted = my_id in votes_now
      waiting_for_opp = i_voted and game_mode == 'pvp'
      hover_rm = btn_rematch.collidepoint(mouse_pos) and not i_voted
      btn_rematch = draw_neon_text(
          screen,
          'Очікуємо суперника...' if waiting_for_opp else 'Ще раз',
          font_menu_h if hover_rm else font_menu_n,
          (255, 255, 0) if hover_rm else (0, 255, 180),
          (WIDTH // 2, HEIGHT // 2 - 15),
          glow_color=(120, 120, 0) if hover_rm else (0, 80, 60),
      )
      if votes_now and not i_voted and game_mode == 'pvp':
        draw_neon_text(
            screen,
            'Суперник хоче зіграти ще раз!',
            font_small,
            (255, 215, 0),
            (WIDTH // 2, HEIGHT // 2 + 25),
            glow_color=(0, 0, 0),
        )
      draw_neon_text(
          screen,
          'Ще раз: кнопка або K | ESC - Меню',
          font_small,
          (200, 200, 200),
          (WIDTH // 2, HEIGHT // 2 + 60),
          glow_color=(0, 0, 0),
      )

      # Статистика матчу
      st = game_state.get('stats') or {}
      secs = int(st.get('time', 0))
      stat_lines = [
          f"Час матчу: {secs // 60}:{secs % 60:02d}",
          f"Ударів по м'ячу: {st.get('hits', 0)}",
          f"Найдовша серія: {st.get('max_rally', 0)}",
      ]
      for i, line_text in enumerate(stat_lines):
        draw_neon_text(
            screen,
            line_text,
            font_main,
            (255, 215, 0),
            (WIDTH // 2, HEIGHT // 2 + 115 + i * 33),
            glow_color=(0, 0, 0),
        )

      keys = key.get_pressed()
      if keys[K_ESCAPE]:
        leave_match()

    elif game_state and 'paddles' in game_state:
      # 1) Спочатку малюємо верхній фон `fon.png`
      if top_bar_bg:
        screen.blit(top_bar_bg, (0, 0))
      else:
        draw.rect(screen, (20, 20, 40), (0, 0, WIDTH, TOP_BAR_HEIGHT))

      overlay = Surface((WIDTH, TOP_BAR_HEIGHT), SRCALPHA)
      overlay.fill((0, 0, 0, 95))
      screen.blit(overlay, (0, 0))
      draw.line(
          screen,
          (0, 255, 180),
          (0, TOP_BAR_HEIGHT),
          (WIDTH, TOP_BAR_HEIGHT),
          2,
      )

      nicknames_dict = game_state.get(
          'nicknames', {0: 'Гравець 1', 1: 'Гравець 2'}
      )
      nick_p0_str = str(nicknames_dict.get('0', 'Гравець 1'))
      nick_p1_str = str(nicknames_dict.get('1', 'Гравець 2'))
      colors_dict = game_state.get('colors') or {}
      col_p0 = tuple(colors_dict.get('0', (0, 191, 255)))
      col_p1 = tuple(colors_dict.get('1', (255, 127, 80)))

      if game_mode == 'train':
        value_p0 = str(game_state.get('rally', 0))  # поточна серія
        value_p1 = str(best_rally_ever)  # рекорд
        nick_p1_str = 'Рекорд'
        col_p1 = (255, 215, 0)
        center_label = 'ТРЕНУВАННЯ'
      else:
        value_p0 = str(game_state['scores'][0])
        value_p1 = str(game_state['scores'][1])
        center_label = 'VS'

      panel_h = TOP_BAR_HEIGHT - 16
      draw_score_panel(
          screen, Rect(12, 8, 285, panel_h), col_p0, nick_p0_str, value_p0, False
      )
      draw_score_panel(
          screen,
          Rect(WIDTH - 297, 8, 285, panel_h),
          col_p1,
          nick_p1_str,
          value_p1,
          True,
      )
      center_surf = font_main.render(center_label, True, (255, 255, 255))
      center_sh = font_main.render(center_label, True, (0, 0, 0))
      center_pos = center_surf.get_rect(center=(WIDTH // 2, TOP_BAR_HEIGHT // 2))
      screen.blit(center_sh, (center_pos.x + 2, center_pos.y + 2))
      screen.blit(center_surf, center_pos)

      is_paused = bool(game_state.get('paused'))

      # Атмосфера арени: світлячки та неонова центральна лінія
      _b = game_state['ball']
      arena_t = max(
          0.0,
          min(
              1.0,
              (py_math.hypot(_b['dx'], _b['dy']) - MIN_SPEED)
              / (MAX_SPEED - MIN_SPEED),
          ),
      )
      if SHOW_STARS:
        update_and_draw_stars(screen, arena_t, is_paused)
      if SHOW_CENTER_LINE:
        draw_center_line(screen, arena_t)

      # Висота ракеток (бонуси можуть змінити її)
      ph_dict = game_state.get('paddle_h') or {}
      ph0 = int(ph_dict.get('0', 130))
      ph1 = int(ph_dict.get('1', 130))

      # 2) Звук удару (на паузі не граємо)
      if not is_paused:
        bx, by = game_state['ball']['x'], game_state['ball']['y']
        ball_rect = Rect(
            bx - BALL_RADIUS, by - BALL_RADIUS, BALL_SIZE, BALL_SIZE
        )
        left_rect = Rect(20, game_state['paddles']['0'], 45, ph0)
        if game_mode == 'train':
          right_rect = Rect(
              WALL_X, TOP_BAR_HEIGHT, WIDTH - WALL_X, HEIGHT - TOP_BAR_HEIGHT
          )
        else:
          right_rect = Rect(WIDTH - 65, game_state['paddles']['1'], 45, ph1)

        current_time = py_time.time()
        if (
            ball_rect.colliderect(left_rect)
            or ball_rect.colliderect(right_rect)
        ) and (current_time - last_hit_time > 0.05):
          if bounce_sound:
            bounce_sound.play()
          last_hit_time = current_time
          # Іскри в кольорі обраного скіна у точці удару
          hit_x = (
              65
              if ball_rect.colliderect(left_rect)
              else (WALL_X if game_mode == 'train' else WIDTH - 65)
          )
          hit_flash[0 if ball_rect.colliderect(left_rect) else 1] = 12
          spawn_burst(hit_x, by, SKIN_COLORS[current_skin_index])
          if py_math.hypot(
              game_state['ball']['dx'], game_state['ball']['dy']
          ) >= 12:
            shake_timer, shake_total, shake_amp = 7, 7, 4  # сильний удар

      # 3) Ракетки та м'яч малюємо ПОВЕРХ, щоб вони завжди були добре видні
      p0_y = max(TOP_BAR_HEIGHT, game_state['paddles']['0'])
      p1_y = max(TOP_BAR_HEIGHT, game_state['paddles']['1'])

      # Неонове світіння ракеток (яскравіше спалахує після удару)
      for gi, gy in enumerate((p0_y, p1_y)):
        if SHOW_PADDLE_GLOW:
          glow_img = paddle_glows[gi]
          glow_img.set_alpha(min(255, 150 + hit_flash[gi] * 9))
          gx = 20 if gi == 0 else WIDTH - 65
          screen.blit(
              glow_img, (gx - PADDLE_GLOW_PAD, gy - PADDLE_GLOW_PAD)
          )
        if hit_flash[gi] > 0 and not is_paused:
          hit_flash[gi] -= 1

      train_now = game_mode == 'train'
      if paddle_image:
        screen.blit(get_paddle_sprite(ph0), (20, p0_y))
        if not train_now:
          screen.blit(get_paddle_sprite(ph1), (WIDTH - 65, p1_y))
      else:
        draw.rect(screen, (0, 255, 0), (20, p0_y, 45, ph0))
        if not train_now:
          draw.rect(screen, (0, 255, 0), (WIDTH - 65, p1_y, 45, ph1))
      if train_now:
        draw_training_wall(screen, hit_flash[1])

      # Бонус на полі та щити біля воріт
      if game_mode != 'train':
        bonus_item = game_state.get('bonus')
        if bonus_item:
          draw_bonus_item(screen, bonus_item)
        eff_now = game_state.get('effects') or {}
        for pid_s, edge_x in (('0', 0), ('1', WIDTH - 10)):
          if (eff_now.get(pid_s) or {}).get('shield'):
            shield_bar.set_alpha(int(150 + 90 * py_math.sin(py_time.time() * 5)))
            screen.blit(shield_bar, (edge_x, TOP_BAR_HEIGHT))

      ball_draw_y = max(
          TOP_BAR_HEIGHT + BALL_RADIUS, game_state['ball']['y']
      )
      if trail_enabled and ball_image and not is_paused:
        trail_x = game_state['ball']['x']
        if ball_trail and abs(ball_trail[-1][0] - trail_x) > 150:
          ball_trail.clear()  # після голу м'яч телепортується
        ball_trail.append((trail_x, ball_draw_y))
        if len(ball_trail) > 8:
          ball_trail.pop(0)
        for idx, (tx, ty) in enumerate(ball_trail[:-1]):
          ball_image.set_alpha(int(110 * (idx + 1) / len(ball_trail)))
          screen.blit(ball_image, (tx - BALL_RADIUS, ty - BALL_RADIUS))
        ball_image.set_alpha(255)

      ball_cx = game_state['ball']['x']
      ball_dx = game_state['ball']['dx']
      ball_speed = py_math.hypot(ball_dx, game_state['ball']['dy'])
      speed_t = max(
          0.0, min(1.0, (ball_speed - MIN_SPEED) / (MAX_SPEED - MIN_SPEED))
      )
      if game_state.get('smash'):
        speed_t = 1.0  # SMASH - вогняна червона аура
      draw_ball_aura(screen, ball_cx, ball_draw_y, speed_t)

      if ball_image:
        if not is_paused:
          # крутимо м'яч: швидше летить - швидше крутиться
          ball_angle = (
              ball_angle + (-1 if ball_dx > 0 else 1) * (4 + ball_speed * 1.2)
          ) % 360
        spun = transform.rotate(ball_image, ball_angle)
        screen.blit(spun, spun.get_rect(center=(int(ball_cx), int(ball_draw_y))))
      else:
        draw.circle(
            screen,
            (255, 100, 0),
            (game_state['ball']['x'], ball_draw_y),
            BALL_RADIUS,
        )

      # Гол: порівнюємо рахунок з попереднім кадром
      sc = list(game_state['scores'])
      if last_scores is not None and sum(sc) == sum(last_scores) + 1:
        scorer = 0 if sc[0] > last_scores[0] else 1
        mine = scorer == my_id
        goal_color = (0, 255, 120) if mine else (255, 90, 90)
        goal_text = 'ГОЛ!' if mine else 'ГОЛ ПРОПУЩЕНО'
        goal_timer = GOAL_FRAMES
        shake_timer, shake_total, shake_amp = 20, 20, 10
        if gool_sound:
          gool_sound.play()  # коментатор кричить «Гол!»
        goal_x = WIDTH - 15 if scorer == 0 else 15
        spawn_burst(
            goal_x, (HEIGHT + TOP_BAR_HEIGHT) // 2, goal_color, 45, 9.0
        )
      last_scores = sc

      # Бонуси: помічаємо підбирання та показуємо активні ефекти
      eff_all = game_state.get('effects') or {}
      if eff_all and game_state.get('bonuses_enabled') and game_mode != 'train':
        for pid_s in ('0', '1'):
          cur = eff_all.get(pid_s) or {}
          old = prev_effects.get(pid_s) or {}
          mine_b = int(pid_s) == my_id
          bonus_msg = None
          if cur.get('big', 0) > old.get('big', 0) + 0.5:
            bonus_msg, bonus_col = (
                ('БІЛЬША РАКЕТКА!', (0, 255, 120))
                if mine_b
                else ('СУПЕРНИК: БІЛЬША РАКЕТКА', (255, 170, 80))
            )
          elif cur.get('small', 0) > old.get('small', 0) + 0.5:
            bonus_msg, bonus_col = (
                ('ТВОЯ РАКЕТКА МЕНША!', (255, 90, 90))
                if mine_b
                else ('СУПЕРНИКУ: МЕНША РАКЕТКА!', (0, 255, 120))
            )
          elif cur.get('shield') and not old.get('shield'):
            bonus_msg, bonus_col = (
                ('ЩИТ!', (0, 191, 255))
                if mine_b
                else ('СУПЕРНИК: ЩИТ', (255, 170, 80))
            )
          elif (
              old.get('shield')
              and not cur.get('shield')
              and (game_state['ball']['x'] < 80 or game_state['ball']['x'] > WIDTH - 80)
          ):
            bonus_msg, bonus_col = ('ЩИТ ВРЯТУВАВ!', (0, 191, 255))
            spawn_burst(
                15 if pid_s == '0' else WIDTH - 15,
                (HEIGHT + TOP_BAR_HEIGHT) // 2,
                bonus_col,
                40,
                8.0,
            )
            shake_timer, shake_total, shake_amp = 10, 10, 5
          if bonus_msg:
            goal_text, goal_color, goal_timer = bonus_msg, bonus_col, GOAL_FRAMES
            paddle_top = game_state['paddles'][pid_s]
            paddle_hh = ph0 if pid_s == '0' else ph1
            spawn_burst(
                45 if pid_s == '0' else WIDTH - 45,
                paddle_top + paddle_hh // 2,
                bonus_col,
                26,
                7.0,
            )

          # плашки активних ефектів під верхньою панеллю
          chips = []
          if cur.get('big', 0) > 0:
            chips.append((f"БІЛЬША {int(cur['big']) + 1}с", (0, 255, 120)))
          if cur.get('small', 0) > 0:
            chips.append((f"МЕНША {int(cur['small']) + 1}с", (255, 90, 90)))
          if cur.get('shield'):
            chips.append(('ЩИТ', (0, 191, 255)))
          chip_x = 12 if pid_s == '0' else WIDTH - 12
          for chip_text, chip_col in chips:
            chip_surf = font_small.render(chip_text, True, chip_col)
            chip_rect = Rect(0, 0, chip_surf.get_width() + 16, 24)
            if pid_s == '0':
              chip_rect.topleft = (chip_x, TOP_BAR_HEIGHT + 6)
              chip_x += chip_rect.w + 6
            else:
              chip_rect.topright = (chip_x, TOP_BAR_HEIGHT + 6)
              chip_x -= chip_rect.w + 6
            draw.rect(screen, (10, 10, 30), chip_rect, border_radius=8)
            draw.rect(screen, chip_col, chip_rect, 2, border_radius=8)
            screen.blit(chip_surf, chip_surf.get_rect(center=chip_rect.center))
      prev_effects = {k: dict(v) for k, v in eff_all.items()} if eff_all else {}

      # --- SMASH: енергія, готовність, вогняний м'яч ---
      energy_now = game_state.get('energy') or [0, 0]
      armed_now = game_state.get('armed') or [False, False]
      smash_now = bool(game_state.get('smash'))
      pulse_s = 0.5 + 0.5 * py_math.sin(py_time.time() * 10)

      for pi in (0, 1):
        energy_disp[pi] += (energy_now[pi] - energy_disp[pi]) * 0.2
        bar = Rect(12 if pi == 0 else WIDTH - 297, TOP_BAR_HEIGHT - 6, 285, 6)
        draw.rect(screen, (20, 20, 40), bar, border_radius=3)
        fill_w = int(bar.w * max(0.0, min(100.0, energy_disp[pi])) / 100)
        full = energy_now[pi] >= 100 or armed_now[pi]
        bar_col = (255, 215, 0) if full else (col_p0 if pi == 0 else col_p1)
        if fill_w > 0:
          fill_rect = Rect(bar.x, bar.y, fill_w, bar.h)
          if pi == 1:
            fill_rect.right = bar.right  # права смужка заповнюється справа
          draw.rect(screen, bar_col, fill_rect, border_radius=3)

        # увімкнений SMASH - ракетка світиться вогнем
        if armed_now[pi] and not (game_mode == 'train' and pi == 1):
          aura_rect = Rect(
              (20 if pi == 0 else WIDTH - 65) - 6,
              (p0_y if pi == 0 else p1_y) - 6,
              57,
              (ph0 if pi == 0 else ph1) + 12,
          )
          draw.rect(
              screen,
              (255, int(110 + 110 * pulse_s), 0),
              aura_rect,
              4,
              border_radius=14,
          )

      my_idx = my_id if my_id in (0, 1) else 0
      if armed_now[my_idx]:
        smash_msg, smash_col = 'SMASH УВІМКНЕНО - БИЙ ПО М\'ЯЧУ!', (255, 140, 0)
      elif energy_now[my_idx] >= 100:
        smash_msg, smash_col = 'SMASH ГОТОВИЙ! ПРОБІЛ або ПКМ', (255, 215, 0)
      else:
        smash_msg = None
      if smash_msg:
        draw_neon_text(
            screen,
            smash_msg,
            font_main,
            (255, int(160 + 90 * pulse_s), 40) if armed_now[my_idx] else smash_col,
            (WIDTH // 2, HEIGHT - 50),
            glow_color=(90, 40, 0),
        )

      if smash_now:
        if not is_paused:
          spawn_burst(
              ball_cx, ball_draw_y, (255, py_random.randint(90, 200), 20), 3, 3.5
          )  # вогняний шлейф
        if not prev_smash:  # саме зараз вдарили SMASH
          goal_text, goal_color, goal_timer = 'SMASH!', (255, 120, 0), GOAL_FRAMES
          shake_timer, shake_total, shake_amp = 16, 16, 12
          flash_timer = FLASH_FRAMES
          spawn_burst(ball_cx, ball_draw_y, (255, 160, 30), 55, 11.0)
      prev_smash = smash_now

      update_and_draw_particles(screen, is_paused)

      if goal_timer > 0:
        if not is_paused:
          goal_timer -= 1
        fade = min(1.0, goal_timer / 25)
        goal_surf = font_win.render(goal_text, True, goal_color)
        goal_surf.set_alpha(int(255 * fade))
        screen.blit(
            goal_surf,
            goal_surf.get_rect(center=(WIDTH // 2, HEIGHT // 2 - 30)),
        )

      # Серія ударів та ліміт очок
      rally_count = game_state.get('rally', 0)
      if rally_count >= 20:
        unlock('rally20')
      if rally_count >= 50:
        unlock('rally50')
      if game_mode == 'train' and rally_count >= 30:
        unlock('train30')
      if rally_count > best_rally_ever:
        best_rally_ever = rally_count  # новий рекорд серії
        save_settings()
      if game_mode == 'train' and prev_rally >= 3 and rally_count == 0:
        goal_text = f'ПРОМАХ! СЕРІЯ: {prev_rally}'
        goal_color = (255, 90, 90)
        goal_timer = GOAL_FRAMES
        shake_timer, shake_total, shake_amp = 12, 12, 6
        spawn_burst(15, (HEIGHT + TOP_BAR_HEIGHT) // 2, goal_color, 30, 7.0)
      prev_rally = rally_count
      if rally_count >= 2:
        if rally_count >= 10:
          rally_col = (255, 90, 60)
        elif rally_count >= 5:
          rally_col = (255, 215, 0)
        else:
          rally_col = (255, 255, 255)
        draw_neon_text(
            screen,
            f'Серія ударів: {rally_count}',
            font_main,
            rally_col,
            (WIDTH // 2, TOP_BAR_HEIGHT + 25),
            glow_color=(0, 0, 0),
        )
      target_score = game_state.get('win_score', 5)
      draw_neon_text(
          screen,
          (
              'Тренування: без рахунку | V - пауза | ESC - меню'
              if game_mode == 'train'
              else f'Гра до {target_score} очок'
          ),
          font_small,
          (220, 220, 220),
          (WIDTH // 2, HEIGHT - 15),
          glow_color=(0, 0, 0),
      )

      if game_state.get('opponent_left'):
        dim_o = Surface((WIDTH, HEIGHT), SRCALPHA)
        dim_o.fill((0, 0, 20, 170))
        screen.blit(dim_o, (0, 0))
        draw_neon_text(
            screen,
            'Суперник вийшов',
            font_win,
            (255, 90, 90),
            (WIDTH // 2, HEIGHT // 2 - 40),
            (80, 0, 0),
        )
        draw_neon_text(
            screen,
            'Чекаємо, поки він повернеться...',
            font_main,
            (255, 215, 0),
            (WIDTH // 2, HEIGHT // 2 + 20),
            glow_color=(0, 0, 0),
        )
        draw_neon_text(
            screen,
            'ESC - меню',
            font_main,
            (200, 200, 200),
            (WIDTH // 2, HEIGHT // 2 + 65),
            glow_color=(0, 0, 0),
        )
      elif game_state.get('waiting_ready') and game_mode == 'pvp':
        draw_neon_text(
            screen,
            'Очікуємо готовність суперника...',
            font_main,
            (0, 255, 0),
            (WIDTH // 2, HEIGHT // 2),
            glow_color=(0, 0, 0),
        )

      # 4) Екран паузи
      if is_paused:
        dim = Surface((WIDTH, HEIGHT), SRCALPHA)
        dim.fill((0, 0, 20, 150))
        screen.blit(dim, (0, 0))
        draw_neon_text(
            screen,
            'ПАУЗА',
            font_win,
            (0, 255, 255),
            (WIDTH // 2, HEIGHT // 2 - 40),
            (0, 60, 80),
        )
        who = game_state.get('paused_by')
        if who:
          draw_neon_text(
              screen,
              f'Пауза: {who}',
              font_main,
              (255, 215, 0),
              (WIDTH // 2, HEIGHT // 2 + 20),
          )
        draw_neon_text(
            screen,
            'V - продовжити | ESC - меню',
            font_main,
            (200, 200, 200),
            (WIDTH // 2, HEIGHT // 2 + 70),
        )

    else:
      draw_neon_text(
          screen,
          'Очікування другого гравця...',
          font_main,
          (255, 255, 0),
          (WIDTH // 2, HEIGHT // 2),
      )

    keys = key.get_pressed()
    mouse_moved = last_mouse_pos is not None and mouse_pos != last_mouse_pos
    if keys[K_w] or keys[K_s]:
      mouse_control = False  # натиснули клавішу - керуємо клавіатурою
    elif mouse_moved:
      mouse_control = True  # поворушили мишкою - керуємо мишкою
    try:
      if keys[K_w]:
        client.send(b'UP\n')
      elif keys[K_s]:
        client.send(b'DOWN\n')
      elif (
          mouse_control
          and game_state.get('winner') is None
          and not game_state.get('paused')
          and mouse_pos[1] != last_mouse_sent
      ):
        client.send(f'MOVE:{mouse_pos[1]}\n'.encode())
        last_mouse_sent = mouse_pos[1]
    except Exception:
      pass

  last_mouse_pos = mouse_pos

  # Досягнення «Модник» та сповіщення про нові досягнення
  if current_skin_index != 0 and current_paddle_index != 0:
    unlock('stylish')
  if toast_timer <= 0 and toast_queue:
    toast_text = toast_queue.pop(0)
    toast_timer = TOAST_FRAMES
  if toast_timer > 0:
    toast_timer -= 1
    toast_fade = min(1.0, toast_timer / 30, (TOAST_FRAMES - toast_timer) / 15)
    draw_toast(screen, toast_text, toast_fade)

  # Білий спалах при SMASH
  if flash_timer > 0 and current_state == STATE_GAME:
    if not game_state.get('paused'):
      flash_surf.set_alpha(int(170 * flash_timer / FLASH_FRAMES))
      screen.blit(flash_surf, (0, 0))
      flash_timer -= 1

  # Тряска екрана (після гола або дуже сильного удару)
  if shake_timer > 0 and current_state == STATE_GAME:
    if not game_state.get('paused'):
      amp = max(1, int(shake_amp * shake_timer / shake_total))
      frame_copy = screen.copy()
      screen.fill((0, 0, 0))
      screen.blit(
          frame_copy,
          (py_random.randint(-amp, amp), py_random.randint(-amp, amp)),
      )
      shake_timer -= 1
  elif current_state != STATE_GAME:
    shake_timer = 0

  present_frame()
  clock.tick(60)

save_settings()
exit()