"""Test exact-owner translation for actual finish diagnostics. No EDA call."""
import argparse,sys,unittest
class ContactFeedback(unittest.TestCase):
    def test_known_owner_and_unknown_ids(self):
        from skill_finish_stage import contact_feedback
        from skill_pipeline import normalize_feedback
        parts={'R1':{'pins':{'1':'A','2':'B'}},'R1.1':{'pins':{'2':'A'}},'C2':{'pins':{'1':'A'}}}
        rows=[dict(kind='SMD',target='R1.1',net='A'),dict(kind='PTH',target='C2.1',net='A'),dict(kind='VIA',target='native-via-id',net='B'),dict(kind='TRACK',target='R1.2',net='UNKNOWN'),dict(kind='SMD',target='FAKE.1',net='UNKNOWN'),dict(kind='SMD',target='R1.1.2',net='A')]
        refs,nets,metrics=contact_feedback(rows,parts,{'unresolved':len(rows)})
        self.assertEqual(refs,['C2','R1','R1.1'])
        self.assertEqual(nets,['A','B'])
        self.assertEqual(len(metrics['unresolved_contacts']),len(rows))
        self.assertEqual(metrics['unresolved_contacts'][2]['target'],'native-via-id')
        state={'status':'needs_review','feedback':[{'kind':'retryable_geometry','source_stage':'finish','message':'actual unresolved contacts','refs':refs,'nets':nets,'metrics':metrics}]}
        self.assertEqual(normalize_feedback('finish',state,{},set(parts),{'A','B'})[0]['refs'],refs)
    def test_ambiguous_and_empty(self):
        from skill_finish_stage import contact_feedback
        clash={'R1':{'pins':{'1.2':'A'}},'R1.1':{'pins':{'2':'A'}}}
        self.assertEqual(contact_feedback([dict(kind='SMD',target='R1.1.2',net='A')],clash,{})[0],[])
        self.assertEqual(contact_feedback([],clash,{}),([],[],{'counts':{},'unresolved_contacts':[]}))
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--app',required=True);args=parser.parse_args()
    sys.path.insert(0,args.app)
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ContactFeedback)).wasSuccessful())
