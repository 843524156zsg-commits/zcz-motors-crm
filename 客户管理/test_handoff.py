import unittest,json,os
from handoff import qualified_at,workspace
from test_last_turn import line,A,B,C
from unittest.mock import patch
import sync_state
def seed_dialog(folder,key):
    path=folder/'资料'
    path.mkdir(exist_ok=True)
    (path/'逐句对照.json').write_text(json.dumps({key:[line(A,'in'),line(B,'out','您好',state='已送达'),line(C,'in','OK')]}))

class GateTest(unittest.TestCase):
    def test_phone_lookup_does_not_promote_or_allow_writes(self):
        r=dict(key='93-6175',phone='+93999006175',waLinked=True,dialog=[self.i,self.o])
        records=dict(rows=[r, dict(r,key='93-0000',phone=''),dict(r,key='93-0001',waLinked=False),
                           dict(r,key='93-0002',firstInquiryStatus='excluded')])
        self.assertEqual(workspace(records)['directRows'],[])
        d=workspace(records,lookup=True)
        self.assertEqual((d['rows'],d['index'],d['tracked']),([],0,0))
        self.assertEqual(len(d['directRows']),1)
        a=d['directRows'][0]
        self.assertEqual(a['replyAccess'],'blocked')
        self.assertTrue(a['lookupOnly'] and a['directOnly'] and not a['salesVisible'])
        self.assertNotIn('directOnly',r)
        r['dialog']=r['dialog']+[self.r]
        self.assertEqual(workspace(records,lookup=True)['rows'],[r])
    def setUp(self):
        self.i,self.o,self.r=line(A,'in'),line(B,'out','AI首接',state='已发送'),line(C,'in','OK')
    def test_actual_second_message_and_no_reopen(self):
        for dlg in [[self.i],[self.i,self.o],[self.i,self.r],[self.o,self.r],[self.i,self.i,self.o],
                    [self.i,self.o,dict(self.o,state='已读')],[self.i,dict(self.o,state='待发送'),self.r],
                    [self.i,dict(self.o,kind='自动问候'),self.r],[self.i,self.o,dict(self.r,kind='广告正文')],
                    [self.i,self.o,dict(self.r,side='note')],[self.i,self.o,dict(self.r,at=B,source='不同来源')]]:
            self.assertFalse(qualified_at(dict(dialog=dlg)),dlg)
        for dlg in [[self.r,self.o,self.i],[self.i,self.o,dict(self.r,at=B)], [self.i,self.o,self.r,dict(self.o,at=C)],
                    [self.i,self.o,dict(self.r,original='',kind='媒体来信',zh='视频待核')]]:
            self.assertTrue(qualified_at(dict(dialog=dlg)),dlg)
    def test_keeps_full_history_filters_counts_and_legacy_cases(self):
        shown={'key':'992-1234B','dialog':[self.i,self.o,self.r]}
        hidden={'key':'992-1234','dialog':[self.i,self.o]}
        dataset={'rows':[shown,hidden],'index':500,'tracked':400}
        view=workspace(dataset)
        self.assertEqual((len(view['rows']),view['index'],view['tracked'],len(dataset['rows'])),(1,1,1,2))
        self.assertEqual(view['rows'][0]['dialog'],shown['dialog'])
        self.assertTrue(shown['salesVisible'])
        self.assertFalse(workspace({'rows':[hidden]})['rows'])
        with patch.object(sync_state,'_latest',return_value=('','',False,[dict(key='992-1234',incoming=True)],True,None)):
            stats=sync_state.describe([shown],visible_only=True)
            self.assertEqual((stats['changes'],stats['unresolved'],stats['unmatchedKeys']),(0,0,[]))
