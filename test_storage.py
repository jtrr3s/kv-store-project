import tempfile
import time
import unittest
import subprocess
import sys
from pathlib import Path
from unittest import mock
from storage import KeyValueStore

MAIN = Path(__file__).with_name("main.py")


class StoreTestCase(unittest.TestCase):

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = Path(temp_dir.name)
        self.db_file = self.folder / "data.db"
        self.db = KeyValueStore(str(self.db_file))

    def reopen(self):
        return KeyValueStore(str(self.db_file))


class StringTests(StoreTestCase):
    def test_set_get_and_overwrite(self):
        self.db.set("color", "blue")
        self.assertEqual(self.db.get("color"), "blue")
        self.db.set("color", "red")
        self.assertEqual(self.db.get("color"), "red")

    def test_value_keeps_spaces(self):
        self.db.set("hello", "Hola")
        self.assertEqual(self.reopen().get("hello"), "Hola")

    def test_missing_key_is_none(self):
        self.assertIsNone(self.db.get("empty"))

    def test_last_write_wins_after_restart(self):
        self.db.set("k", "1")
        self.db.set("k", "2")
        self.assertEqual(self.reopen().get("k"), "2")

    def test_delete_and_exists(self):
        self.db.set("x", "1")
        self.assertTrue(self.db.exists("x"))
        self.assertEqual(self.db.delete("x"), 1)
        self.assertFalse(self.db.exists("x"))
        self.assertEqual(self.db.delete("x"), 0)

    def test_delete_survives_restart(self):
        self.db.set("x", "1")
        self.db.delete("x")
        self.assertFalse(self.reopen().exists("x"))

    def test_mset_mget(self):
        self.db.mset([("a", "one"), ("b", "two")])
        self.assertEqual(self.db.mget(["a", "missing", "b"]), ["one", None, "two"])

    def test_range_is_sorted_and_inclusive(self):
        self.db.mset([("tiger", "3"), ("lion", "1"), ("panda", "2")])
        self.assertEqual(
            self.db.range("lion", "panda"), [("lion", "1"), ("panda", "2")]
        )

    def test_incr_decr(self):
        self.assertEqual(self.db.incr("count"), 1)
        self.assertEqual(self.db.incr("count"), 2)
        self.assertEqual(self.db.decr("count"), 1)
        self.assertEqual(self.reopen().get("count"), "1")

    def test_incr_rejects_non_numbers(self):
        self.db.set("name", "abc")
        with self.assertRaises(ValueError):
            self.db.incr("name")

    def test_flushdb_persists(self):
        self.db.set("a", "1")
        self.db.flushdb()
        self.assertFalse(self.db.exists("a"))
        self.assertFalse(self.reopen().exists("a"))


class ExpiryTests(StoreTestCase):
    def test_ttl_values(self):
        self.db.set("plain", "v")
        self.assertEqual(self.db.ttl("plain"), -1)
        self.assertEqual(self.db.ttl("missing"), -2)

    def test_expire_sets_ttl(self):
        self.db.set("short", "value")
        self.assertEqual(self.db.expire("short", 30), 1)
        self.assertTrue(0 < self.db.ttl("short") <= 30)
        self.assertEqual(self.db.expire("missing", 30), 0)

    def test_key_disappears_after_ttl(self):
        now = time.time()
        with mock.patch("time.time", return_value=now):
            self.db.set("k", "v")
            self.db.expire("k", 10)
        with mock.patch("time.time", return_value=now + 11):
            self.assertIsNone(self.db.get("k"))
            self.assertEqual(self.db.ttl("k"), -2)

    def test_expiry_survives_restart(self):
        self.db.set("k", "v")
        self.db.expire("k", 30)
        reopened = self.reopen()
        self.assertEqual(reopened.get("k"), "v")
        self.assertTrue(0 < reopened.ttl("k") <= 30)

    def test_set_clears_ttl(self):
        self.db.set("k", "v")
        self.db.expire("k", 30)
        self.db.set("k", "new")
        self.assertEqual(self.db.ttl("k"), -1)


class TransactionTests(StoreTestCase):
    def test_commit_persists(self):
        self.db.begin()
        self.db.set("committed", "yes")
        self.db.commit()
        self.assertEqual(self.reopen().get("committed"), "yes")

    def test_abort_rolls_back_memory(self):
        self.db.set("kept", "old")
        self.db.begin()
        self.db.set("kept", "new")
        self.db.set("temporary", "value")
        self.db.abort()
        self.assertEqual(self.db.get("kept"), "old")
        self.assertIsNone(self.db.get("temporary"))

    def test_abort_writes_nothing_to_disk(self):
        self.db.set("a", "1")
        size = self.db_file.stat().st_size
        self.db.begin()
        self.db.set("b", "2")
        self.db.abort()
        self.assertEqual(self.db_file.stat().st_size, size)

    def test_uncommitted_work_is_not_saved(self):
        self.db.begin()
        self.db.set("ghost", "boo")
        self.assertIsNone(self.reopen().get("ghost"))

    def test_bad_transaction_calls(self):
        self.assertFalse(self.db.commit())
        self.assertFalse(self.db.abort())
        self.assertTrue(self.db.begin())
        self.assertFalse(self.db.begin())


class HashAndListTests(StoreTestCase):
    def test_hset_return_values(self):
        self.assertEqual(self.db.hset("h", "f", "1"), 1)
        self.assertEqual(self.db.hset("h", "f", "2"), 0)

    def test_hash_commands(self):
        self.db.hset("user", "name", "Jackie")
        self.db.hset("user", "major", "CS")
        self.assertEqual(self.db.hget("user", "name"), "Jackie")
        self.assertIsNone(self.db.hget("user", "nope"))
        self.assertEqual(self.db.hgetall("user"), [["name", "Jackie"], ["major", "CS"]])
        self.assertEqual(self.reopen().hget("user", "major"), "CS")

    def test_list_commands(self):
        self.db.rpush("items", "a")
        self.db.rpush("items", "b")
        self.assertEqual(self.db.lpush("items", "start"), 3)
        self.assertEqual(self.db.lrange("items", 0, -1), ["start", "a", "b"])
        self.assertEqual(self.reopen().lrange("items", 0, -1), ["start", "a", "b"])

    def test_lrange_bounds(self):
        for item in "abc":
            self.db.rpush("l", item)
        self.assertEqual(self.db.lrange("l", 1, 1), ["b"])
        self.assertEqual(self.db.lrange("l", -2, -1), ["b", "c"])
        self.assertEqual(self.db.lrange("l", 0, 99), ["a", "b", "c"])
        self.assertEqual(self.db.lrange("l", 5, 9), [])
        self.assertEqual(self.db.lrange("missing", 0, -1), [])

    def test_lpop_and_rpop(self):
        for item in ("a", "b", "c"):
            self.db.rpush("l", item)
        self.assertEqual(self.db.lpop("l"), "a")
        self.assertEqual(self.db.rpop("l"), "c")
        self.assertEqual(self.reopen().lrange("l", 0, -1), ["b"])

    def test_pop_on_empty_or_missing_list(self):
        self.assertIsNone(self.db.lpop("missing"))
        self.db.rpush("l", "only")
        self.db.lpop("l")
        self.assertIsNone(self.db.rpop("l"))
        self.assertFalse(self.db.exists("l"))

    def test_wrong_type_is_an_error(self):
        self.db.set("s", "text")
        with self.assertRaises(TypeError):
            self.db.hset("s", "f", "v")
        with self.assertRaises(TypeError):
            self.db.rpush("s", "v")


class LogRecoveryTests(StoreTestCase):
    def test_half_written_last_line_is_ignored(self):
        self.db.set("good", "1")
        with open(self.db_file, "a", encoding="utf-8", newline="") as log:
            log.write("SET broken val")
        reopened = self.reopen()
        self.assertEqual(reopened.get("good"), "1")
        self.assertIsNone(reopened.get("broken"))

    def test_writes_after_a_partial_line_are_kept(self):
        with open(self.db_file, "a", encoding="utf-8", newline="") as log:
            log.write("SET broken val")
        reopened = self.reopen()
        reopened.set("fresh", "2")
        self.assertEqual(self.reopen().get("fresh"), "2")

    def test_unfinished_transaction_block_is_dropped(self):
        self.db.set("a", "1")
        with open(self.db_file, "a", encoding="utf-8", newline="") as log:
            log.write("BEGIN\nSET b 2\n")
        reopened = self.reopen()
        self.assertEqual(reopened.get("a"), "1")
        self.assertIsNone(reopened.get("b"))


class CommandLineTests(StoreTestCase):
    def run_cli(self, *lines):
        result = subprocess.run(
            [sys.executable, str(MAIN)],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            cwd=self.folder,
            check=True,
        )
        return result.stdout.splitlines()

    def test_set_get_and_missing(self):
        out = self.run_cli("SET a hello world", "GET a", "GET nope", "EXIT")
        self.assertEqual(out, ["OK", "hello world", "", "BYE"])

    def test_range_prints_keys_then_end(self):
        out = self.run_cli("MSET b 1 c 2 d 3 e 4", "RANGE b d", "EXIT")
        self.assertEqual(out, ["OK", "b", "c", "d", "END", "BYE"])

    def test_data_survives_restart(self):
        self.run_cli("SET a 1", "EXIT")
        self.assertEqual(self.run_cli("GET a", "EXIT"), ["1", "BYE"])

    def test_bad_input_prints_error(self):
        out = self.run_cli("GET", "SET onlykey", "NOPE", "INCR", "EXIT")
        self.assertEqual(out, ["ERROR", "ERROR", "ERROR", "ERROR", "BYE"])


if __name__ == "__main__":
    unittest.main()
