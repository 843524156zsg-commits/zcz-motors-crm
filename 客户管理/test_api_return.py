"""Only synthetic messages, no user data or network."""
import unittest
import sales, whatsapp_events

class Return(unittest.TestCase):
 def row(self):
    stamp='2026-12-27T10:12'
    m=dict(at=stamp,original='Please send the photos',source=whatsapp_events.SOURCE,side='in')
    return dict(model='Wuling 440EV',category='hold',guard='待核',waLinked=True,salesVisible=True,
       lastAt=stamp,lastIn=stamp,lastOut='2026-12-27T10:07',lastSide='in',lastCheck='verify',
       acts=[dict(archiveOnly=True,confirmed=True,inbound=True,dialog=[m])],
       dialog=[dict(m,source='核对译文',zh='请把照片发来。')])
 def test_actionable_after_translation(self):
    d=sales.annotate(self.row())
    self.assertEqual((d['salesOwner'],d['salesStage'],d['handoff']),('Henry','待人工回复',True))
    self.assertEqual((d['category'],d['lastCheck'],d['guard']),('hold','verify','待核'))
 def test_no_override(self):
    for diff in [dict(waLinked=False),dict(salesVisible=False),dict(lastProtected=True),
          dict(category='stop'),dict(category='manual'),dict(guard='暂停'),dict(locked='明确暂停'),
          dict(edits=[dict(category='hold')]),dict(lastOut=self.row()['lastAt']),dict(acts=[]),
          dict(guard='重号待核'),dict(lastSide='out'),dict(lastCheck='protected')]:
       self.assertFalse(sales.annotate(dict(self.row(),**diff))['handoff'])
    for change in [dict(original='unmatched'),dict(zh='原文不明'),dict(zh='已收到您的消息')]:
       d=self.row()
       d['dialog'][0].update(change)
       self.assertFalse(sales.api_return(d))
