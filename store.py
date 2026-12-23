# -*- coding: utf-8 -*-
"""Хранилище комнат: чтобы они переживали перезапуск сервера, обновление и засыпание.

Адрес хранилища (Redis / Render Key Value) берётся из переменной окружения REDIS_URL.
Без неё игра работает как раньше: комнаты живут только в памяти.
Если хранилище недоступно, игра продолжается, просто комнаты не сохраняются.
"""
import asyncio
import json
import secrets

PREFIX = 'katariq:'


class Store:
    def __init__(self, url, ttl):
        import redis.asyncio as redis
        self.db = redis.from_url(url, decode_responses=True, socket_timeout=3, socket_connect_timeout=3)
        self.ttl = ttl
        # При обновлении сайта старый и новый сервер какое-то время работают вместе.
        # Комнатой владеет тот, кто забрал её последним, — двух копий партии не будет.
        self.me = secrets.token_hex(8)
        self.dirty = {}            # код -> комната, которую надо сохранить
        self.task = None
        self.on_lost = None        # вызывается, когда комнату забрал другой сервер
        self.failing = False

    def save_soon(self, room):
        """Сохранить последнее состояние комнаты, не задерживая ход."""
        self.dirty[room.code] = room
        if self.task is None or self.task.done():
            self.task = asyncio.get_running_loop().create_task(self._flush())

    async def _flush(self):
        while self.dirty:
            code, room = self.dirty.popitem()
            try:
                owner = await self.db.get(PREFIX + 'owner:' + code)
                if owner not in (None, self.me):
                    await self.on_lost(room)
                    continue
                async with self.db.pipeline() as p:
                    p.set(PREFIX + 'room:' + code, json.dumps(room.dump(), ensure_ascii=False), ex=self.ttl)
                    p.set(PREFIX + 'owner:' + code, self.me, ex=self.ttl)
                    await p.execute()
                self.failing = False
            except Exception as e:
                if not self.failing:
                    print(f'Комнаты не сохраняются: {type(e).__name__}', flush=True)
                self.failing = True

    async def load(self, code):
        """Забрать комнату себе. None — такой нет. Ошибка связи — исключение."""
        data = await self.db.get(PREFIX + 'room:' + code)
        if data is None:
            return None
        await self.db.set(PREFIX + 'owner:' + code, self.me, ex=self.ttl)
        # прежний владелец мог успеть записать ход между двумя командами — читаем ещё раз
        return json.loads(await self.db.get(PREFIX + 'room:' + code) or data)

    async def exists(self, code):
        try:
            return bool(await self.db.exists(PREFIX + 'room:' + code))
        except Exception:
            return False

    async def delete(self, code):
        self.dirty.pop(code, None)
        try:
            await self.db.delete(PREFIX + 'room:' + code, PREFIX + 'owner:' + code)
        except Exception:
            pass

    async def close(self):
        if self.task is not None:
            await self.task
        await self.db.aclose()
