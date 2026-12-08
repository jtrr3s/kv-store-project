from storage import KeyValueStore


def show(value):
    print("" if value is None else value)


def do_set(db, args):
    db.set(args[0], args[1])
    print("OK")


def do_get(db, args):
    show(db.get(args[0]))


def do_del(db, args):
    print(sum(db.delete(key) for key in args))


def do_exists(db, args):
    print(int(db.exists(args[0])))


def do_mset(db, args):
    if len(args) % 2:
        raise ValueError("MSET needs key/value pairs")
    db.mset(list(zip(args[::2], args[1::2])))
    print("OK")


def do_mget(db, args):
    for value in db.mget(args):
        show(value)


def do_expire(db, args):
    print(db.expire(args[0], int(args[1])))


def do_ttl(db, args):
    print(db.ttl(args[0]))


def do_range(db, args):
    for key, _ in db.range(args[0], args[1]):
        print(key)
    print("END")


def do_begin(db, args):
    print("OK" if db.begin() else "ERROR")


def do_commit(db, args):
    print("OK" if db.commit() else "ERROR")


def do_abort(db, args):
    print("OK" if db.abort() else "ERROR")


def do_hset(db, args):
    print(db.hset(args[0], args[1], args[2]))


def do_hget(db, args):
    show(db.hget(args[0], args[1]))


def do_hgetall(db, args):
    for field, value in db.hgetall(args[0]):
        print(field, value)


def do_lpush(db, args):
    print(db.lpush(args[0], args[1]))


def do_rpush(db, args):
    print(db.rpush(args[0], args[1]))


def do_lrange(db, args):
    for value in db.lrange(args[0], int(args[1]), int(args[2])):
        print(value)


def do_lpop(db, args):
    show(db.lpop(args[0]))


def do_rpop(db, args):
    show(db.rpop(args[0]))


def do_incr(db, args):
    print(db.incr(args[0]))


def do_decr(db, args):
    print(db.decr(args[0]))


def do_flushdb(db, args):
    db.flushdb()
    print("OK")


COMMANDS = {
    "SET": (do_set, 2, 2, 2),
    "GET": (do_get, 1, 1, -1),
    "DEL": (do_del, 1, None, -1),
    "EXISTS": (do_exists, 1, 1, -1),
    "MSET": (do_mset, 2, None, -1),
    "MGET": (do_mget, 1, None, -1),
    "EXPIRE": (do_expire, 2, 2, -1),
    "TTL": (do_ttl, 1, 1, -1),
    "RANGE": (do_range, 2, 2, -1),
    "BEGIN": (do_begin, 0, 0, -1),
    "COMMIT": (do_commit, 0, 0, -1),
    "ABORT": (do_abort, 0, 0, -1),
    "HSET": (do_hset, 3, 3, 3),
    "HGET": (do_hget, 2, 2, -1),
    "HGETALL": (do_hgetall, 1, 1, -1),
    "LPUSH": (do_lpush, 2, 2, 2),
    "RPUSH": (do_rpush, 2, 2, 2),
    "LPOP": (do_lpop, 1, 1, -1),
    "RPOP": (do_rpop, 1, 1, -1),
    "LRANGE": (do_lrange, 3, 3, -1),
    "INCR": (do_incr, 1, 1, -1),
    "DECR": (do_decr, 1, 1, -1),
    "FLUSHDB": (do_flushdb, 0, 0, -1),
}


def run_command(db, line):
    name = line.split(maxsplit=1)[0].upper()
    if name == "EXIT":
        db.abort()
        print("BYE")
        return False
    if name not in COMMANDS:
        print("ERROR")
        return True
    handler, low, high, limit = COMMANDS[name]
    args = line.split(maxsplit=limit)[1:]
    if len(args) < low or (high is not None and len(args) > high):
        print("ERROR")
        return True
    try:
        handler(db, args)
    except (ValueError, TypeError):
        print("ERROR")
    return True


def main():
    db = KeyValueStore()
    while True:
        try:
            line = input().strip()
        except EOFError:
            break
        if line and not run_command(db, line):
            break


if __name__ == "__main__":
    main()
