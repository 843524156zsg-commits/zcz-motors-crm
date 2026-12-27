"""纯内存替身测试，不调用 macOS 钥匙串，不接触真实账号。"""
import ctypes as ct
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

if __package__:
    from . import ycloud_vault as vault
else:
    import ycloud_vault as vault


CONFIG = dict(endpoint_id="test-endpoint", secret="fictional-signing-secret",
              waba_id="123", phone_number_id="456")
ROUTE = dict(origin="https://demo-test.chatgpt.site", route_key="a" * 64, hook="b" * 64)


class MemoryChain(vault._Keychain):
    def __init__(self):
        self.records = {}
        self.interactive = 1
        self.refs = set()
        self.buf = None
        self.error = 0
        self.writes = 0

    def get_ui(self, state):
        state._obj.value = self.interactive
        return 0

    def set_ui(self, enabled):
        self.interactive = enabled
        return 0

    def default(self, chain):
        assert not self.interactive
        self.refs.add(101)
        chain._obj.value = 101
        return 0

    def find(self, chain, n, service, m, slot, length, raw, item):
        assert not self.interactive and chain.value == 101
        assert service == vault._SERVICE and n == len(service) and m == len(slot)
        if self.error:
            return self.error
        if slot not in self.records:
            return vault._NOT_FOUND
        if item is not None:
            assert length is None and raw is None
            self.updating = slot
            self.refs.add(102)
            item._obj.value = 102
        else:
            data = self.records[slot]
            self.buf = ct.create_string_buffer(data)
            length._obj.value, raw._obj.value = len(data), ct.addressof(self.buf)
        return 0

    def add(self, chain, n, service, m, slot, size, data, item):
        assert not self.interactive and slot not in self.records and size == len(data)
        assert item is None
        self.records[slot] = data
        self.writes += 1
        return 0

    def update(self, item, attrs, size, data):
        assert not self.interactive and item.value == 102 and self.updating in self.records
        assert attrs is None and size == len(data)
        self.records[self.updating] = data
        self.writes += 1
        return 0

    def free(self, attrs, raw):
        assert attrs is None and raw.value == ct.addressof(self.buf)
        self.buf = None
        return 0

    def release(self, pointer):
        self.refs.remove(pointer.value)


class Tests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryChain()
        stub = patch.object(vault, "_Keychain", return_value=self.store)
        self.native = stub.start()
        self.addCleanup(stub.stop)

    def tearDown(self):
        self.assertFalse(self.store.refs)
        self.assertIsNone(self.store.buf)
        self.assertEqual(self.store.interactive, 1)

    def test_roundtrip_and_independent_updates(self):
        self.assertIsNone(vault.load_config())
        self.assertIsNone(vault.load_route())
        self.assertIsNone(vault.save_config(CONFIG))
        self.assertIsNone(vault.load_route())
        self.assertIsNone(vault.save_route(ROUTE))
        self.assertEqual(vault.load_config(), CONFIG)
        self.assertEqual(vault.load_route(), ROUTE)
        rotated = dict(CONFIG, secret="fictional-replacement-secret")
        vault.save_config(rotated)
        self.assertEqual(vault.load_route(), ROUTE)
        changed = dict(ROUTE, hook="f" * 64)
        vault.save_route(changed)
        self.assertEqual(vault.load_route(), changed)
        self.assertEqual(vault.load_config(), rotated)
        self.assertEqual(len(self.store.records), 2)

    def test_unexpected_or_invalid_fields_never_reach_keychain(self):
        for save, sample in [(vault.save_config, CONFIG), (vault.save_route, ROUTE)]:
            for bad in ([], {}, None, dict(sample, api_key="dummy"), dict(sample, apiKey="dummy")):
                with self.assertRaises(vault.VaultError):
                    save(bad)
            for key in sample:
                for bad in (None, 1, False, "", " ", "\0", "x\ny", "x" * 5000):
                    with self.assertRaises(vault.VaultError):
                        save(dict(sample, **{key: bad}))
        self.native.assert_not_called()

    def test_origin_and_hex(self):
        for origin in ("http://demo.chatgpt.site", "https://.chatgpt.site", "https://chatgpt.site",
                       "https://demo.chatgpt.site:443", "https://demo.chatgpt.site.evil.invalid",
                       "https://demo.chatgpt.site/", "https://user@demo.chatgpt.site",
                       "https://a-.chatgpt.site", "https://127.0.0.1"):
            with self.assertRaises(vault.VaultError):
                vault.save_route(dict(ROUTE, origin=origin))
        for field in ("hook", "route_key"):
            for bad in ("c" * 63, "a" * 65, "x" * 64, "B" * 64):
                with self.assertRaises(vault.VaultError):
                    vault.save_route(dict(ROUTE, **{field: bad}))
        self.native.assert_not_called()

    def test_missing_is_distinct_from_unreadable(self):
        self.store.error = -25308
        with self.assertRaises(vault.VaultError):
            vault.load_config()
        with self.assertRaises(vault.VaultError):
            vault.save_config(CONFIG)
        self.assertEqual(self.store.writes, 0)

    def test_corrupt_data_does_not_leak_or_overwrite(self):
        for bad in (b"", b"\xff", b"x" * 4097, b'{"api_key":"test-private"}',
                    b'{"secret":"test-private","secret":"other","waba_id":"1",'
                    b'"endpoint_id":"2","phone_number_id":"3"}'):
            self.store.records[vault._CONFIG] = bad
            with self.assertRaises(vault.VaultError) as caught:
                vault.load_config()
            self.assertNotIn("test-private", str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        self.assertEqual(self.store.writes, 0)

    def test_errors_and_output_are_sanitized(self):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            vault.save_config(CONFIG)
            with patch.object(self.store, "update", side_effect=OSError(CONFIG["secret"])):
                with self.assertRaises(vault.VaultError) as caught:
                    vault.save_config(CONFIG)
            self.assertNotIn(CONFIG["secret"], str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(vault.load_config(), CONFIG)
        self.assertEqual(buf.getvalue(), "")

    def test_ui_state_remains_disabled_if_already_disabled(self):
        self.store.interactive = 0
        try:
            vault.save_route(ROUTE)
            self.assertEqual(self.store.interactive, 0)
        finally:
            self.store.interactive = 1


if __name__ == "__main__":
    unittest.main()
