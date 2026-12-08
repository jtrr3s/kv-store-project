import math
import os
import time


class Entry:
    def __init__(self, key, kind, value):
        self.key = key
        self.kind = kind
        self.value = value
        self.expires_at = None

    def copy(self):
        value = self.value
        if self.kind == "hash":
            value = [pair[:] for pair in value]
        elif self.kind == "list":
            value = value[:]
        clone = Entry(self.key, self.kind, value)
        clone.expires_at = self.expires_at
        return clone


class KeyValueStore:
    def __init__(self, filename="data.db"):
        self.filename = filename
        self.entries = []
        self.in_transaction = False
        self.pending = []
        self.backup = None
        self._load()

    def _load(self):
        """Rebuild the index by replaying data.db."""
        if not os.path.exists(self.filename):
            open(self.filename, "a", encoding="utf-8").close()
            return
        with open(self.filename, "r", encoding="utf-8", newline="") as log:
            content = log.read()
        if content and not content.endswith("\n"):
            content = content[: content.rfind("\n") + 1]
            with open(self.filename, "w", encoding="utf-8", newline="") as log:
                log.write(content)
        block = None
        for line in content.split("\n")[:-1]:
            if line == "BEGIN":
                block = []
            elif line == "COMMIT" and block is not None:
                for item in block:
                    self._replay(item)
                block = None
            elif block is not None:
                block.append(line)
            else:
                self._replay(line)
        now = time.time()
        self.entries = [e for e in self.entries if not self._expired(e, now)]

    def _replay(self, line):
        try:
            self._apply(line)
        except (ValueError, IndexError, TypeError):
            pass

    def _apply(self, line):
        """Apply one log line to memory only (never writes to the log)."""
        op = line.split(maxsplit=1)[0]
        if op == "SET":
            _, key, value = line.split(maxsplit=2)
            self._mem_set(key, value)
        elif op == "DEL":
            self._mem_del(line.split()[1])
        elif op == "EXPIRE":
            _, key, when = line.split()
            entry = self._find(key)
            if entry is not None:
                entry.expires_at = float(when)
        elif op == "HSET":
            _, name, field, value = line.split(maxsplit=3)
            self._mem_hset(name, field, value)
        elif op in ("LPUSH", "RPUSH"):
            _, key, value = line.split(maxsplit=2)
            self._mem_push(key, value, op == "LPUSH")
        elif op in ("LPOP", "RPOP"):
            self._mem_pop(line.split()[1], op == "LPOP")
        elif op == "FLUSHDB":
            self.entries = []

    def _append(self, lines):
        with open(self.filename, "a", encoding="utf-8", newline="") as log:
            log.write("\n".join(lines) + "\n")
            log.flush()
            os.fsync(log.fileno())

    def _log(self, line):
        if self.in_transaction:
            self.pending.append(line)
        else:
            self._append([line])

    def _find(self, key):
        for entry in self.entries:
            if entry.key == key:
                return entry
        return None

    @staticmethod
    def _expired(entry, now=None):
        if entry.expires_at is None:
            return False
        return entry.expires_at <= (time.time() if now is None else now)

    def _live(self, key):
        """Find a key, deleting it first if its TTL has run out."""
        entry = self._find(key)
        if entry is not None and self._expired(entry):
            self._mem_del(key)
            self._log(f"DEL {key}")
            return None
        return entry

    def _typed(self, key, kind):
        entry = self._live(key)
        if entry is not None and entry.kind != kind:
            raise TypeError("WRONGTYPE")
        return entry

    def _mem_set(self, key, value):
        entry = self._find(key)
        if entry is None:
            self.entries.append(Entry(key, "string", value))
        else:
            entry.kind = "string"
            entry.value = value
            entry.expires_at = None

    def _mem_del(self, key):
        entry = self._find(key)
        if entry is None:
            return False
        self.entries.remove(entry)
        return True

    def _mem_hset(self, name, field, value):
        """Return 1 if the field is new, 0 if it was updated."""
        entry = self._find(name)
        if entry is None:
            entry = Entry(name, "hash", [])
            self.entries.append(entry)
        elif entry.kind != "hash":
            raise TypeError("WRONGTYPE")
        for pair in entry.value:
            if pair[0] == field:
                pair[1] = value
                return 0
        entry.value.append([field, value])
        return 1

    def _mem_push(self, key, value, at_front):
        entry = self._find(key)
        if entry is None:
            entry = Entry(key, "list", [])
            self.entries.append(entry)
        elif entry.kind != "list":
            raise TypeError("WRONGTYPE")
        if at_front:
            entry.value.insert(0, value)
        else:
            entry.value.append(value)
        return len(entry.value)

    def _mem_pop(self, key, at_front):
        """Remove and return one list element, or None if there is none."""
        entry = self._find(key)
        if entry is None:
            return None
        if entry.kind != "list":
            raise TypeError("WRONGTYPE")
        value = entry.value.pop(0 if at_front else -1)
        if not entry.value:
            self.entries.remove(entry)
        return value

    def set(self, key, value):
        self._mem_set(key, value)
        self._log(f"SET {key} {value}")

    def get(self, key):
        entry = self._typed(key, "string")
        return None if entry is None else entry.value

    def delete(self, key):
        if self._live(key) is None:
            return 0
        self._mem_del(key)
        self._log(f"DEL {key}")
        return 1

    def exists(self, key):
        return self._live(key) is not None

    def mset(self, pairs):
        for key, value in pairs:
            self.set(key, value)

    def mget(self, keys):
        return [self.get(key) for key in keys]

    def incr(self, key):
        return self._add(key, 1)

    def decr(self, key):
        return self._add(key, -1)

    def _add(self, key, amount):
        current = self.get(key)
        total = (int(current) if current is not None else 0) + amount
        self.set(key, str(total))
        return total

    def expire(self, key, seconds):
        entry = self._live(key)
        if entry is None or seconds <= 0:
            return 0
        entry.expires_at = time.time() + seconds
        self._log(f"EXPIRE {key} {entry.expires_at!r}")
        return 1

    def ttl(self, key):
        entry = self._live(key)
        if entry is None:
            return -2
        if entry.expires_at is None:
            return -1
        return max(0, math.ceil(entry.expires_at - time.time()))

    def range(self, start, end):
        found = []
        for entry in self.entries[:]:
            if self._live(entry.key) is None or entry.kind != "string":
                continue
            if start <= entry.key <= end:
                found.append((entry.key, entry.value))
        found.sort()
        return found

    def begin(self):
        if self.in_transaction:
            return False
        self.in_transaction = True
        self.pending = []
        self.backup = [entry.copy() for entry in self.entries]
        return True

    def commit(self):
        if not self.in_transaction:
            return False
        if self.pending:
            self._append(["BEGIN"] + self.pending + ["COMMIT"])
        self._end_transaction()
        return True

    def abort(self):
        if not self.in_transaction:
            return False
        self.entries = self.backup
        self._end_transaction()
        return True

    def _end_transaction(self):
        self.in_transaction = False
        self.pending = []
        self.backup = None

    def hset(self, name, field, value):
        self._typed(name, "hash")
        created = self._mem_hset(name, field, value)
        self._log(f"HSET {name} {field} {value}")
        return created

    def hget(self, name, field):
        entry = self._typed(name, "hash")
        if entry is None:
            return None
        for pair in entry.value:
            if pair[0] == field:
                return pair[1]
        return None

    def hgetall(self, name):
        entry = self._typed(name, "hash")
        if entry is None:
            return []
        return [pair[:] for pair in entry.value]

    def lpush(self, key, value):
        self._typed(key, "list")
        size = self._mem_push(key, value, True)
        self._log(f"LPUSH {key} {value}")
        return size

    def rpush(self, key, value):
        self._typed(key, "list")
        size = self._mem_push(key, value, False)
        self._log(f"RPUSH {key} {value}")
        return size

    def lpop(self, key):
        return self._pop(key, "LPOP", True)

    def rpop(self, key):
        return self._pop(key, "RPOP", False)

    def _pop(self, key, op, at_front):
        entry = self._typed(key, "list")
        if entry is None:
            return None
        value = self._mem_pop(key, at_front)
        self._log(f"{op} {key}")
        return value

    def lrange(self, key, start, stop):
        entry = self._typed(key, "list")
        if entry is None:
            return []
        size = len(entry.value)
        if start < 0:
            start = max(0, size + start)
        if stop < 0:
            stop = size + stop
        if start >= size or stop < start:
            return []
        end = stop + 1
        return entry.value[start:end]

    def flushdb(self):
        self.entries = []
        self._log("FLUSHDB")
