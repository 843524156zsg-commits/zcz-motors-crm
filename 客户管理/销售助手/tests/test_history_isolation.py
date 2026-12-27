"""Isolated in-memory CSV imports. No pilot or real business store."""
import sqlite3
import unittest
import support


class ReservedHistoryTest(unittest.TestCase):
    def test_customer_and_business_fields_are_checked_as_full_numbers(self):
        for value in ['0210005701','+64 21 000 5701','64210005701','0064-21-000-5701',
                      '+64 (0)21 000 5701','０２１０００５７０１']:
            for field in ['contact','account']:
                item={'account':'demo','contact':'sample'}
                item[field]=value
                with self.assertRaisesRegex(ValueError,'测试号码'):
                    support._archive_entry(item)

    def test_mixed_csv_rejects_only_test_identity_in_preview_and_import(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.execute('CREATE TABLE conversations(id TEXT PRIMARY KEY,name,lang,owner,mode,channel,updated,batch,needs,intent)')
        db.execute('CREATE TABLE messages(id,cid,side,original,zh,at,status,kind,source,batch)')
        support.init(db)
        csv='contact,account\n0210005701,demo\n+64210015701,demo\nsample,+64210005701\n'
        for op in ('preview','import'):
            result=support.history(db,dict(op=op,csv=csv),'管理员')
            self.assertEqual((result['success'],result['failed']),(1,2))
        self.assertEqual(db.execute('SELECT count(*) FROM support_archive').fetchone()[0],1)
        self.assertEqual(db.execute('SELECT contact FROM support_archive').fetchone()[0],'64210015701')


if __name__=='__main__':
    unittest.main()
