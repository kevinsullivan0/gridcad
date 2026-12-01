"""Synthetic precision-fallback tests; no native project data."""
import copy
import json
from unittest import mock
from decimal import Decimal as D
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import desktop_core as core
from tools.make_desktop_examples import create, make_workbook
op=core.op


class BoundedRoundingTests(unittest.TestCase):
    def test_exact_default_and_explicit_offer(self):
        original='30.2013422818792/29.5973154362416/30.2013422818792/0/0/10.0000000000001'
        book={'Recipes':{'A1':{'value':original,'formula':False,'type':'s'}}}
        with self.assertRaises(op.ValidationError):
            core.read_rectangle(book,'Recipes','A1:A1')
        with self.assertRaises(core.RoundingAvailable) as offered:
            core.read_rectangle(book,'Recipes','A1:A1',offer_rounding=True)
        self.assertEqual(offered.exception.count,1)
        self.assertLessEqual(offered.exception.max_delta,D('1e-10'))
        rows,_=core.read_rectangle(book,'Recipes','A1:A1',numeric_policy=op.ROUNDING_POLICY,numeric_max_error=str(offered.exception.max_delta))
        self.assertEqual(sum(map(D,rows[0]['percentages'])),100)
        self.assertEqual(rows[0]['numeric_adjustment']['original'],original)
        self.assertEqual(book['Recipes']['A1']['value'],original)
        self.assertEqual(core.suggest_range(book['Recipes']),'A1:A1')

    def test_invalid_channel_values_and_all_zero_refused(self):
        for invalid in ['-1/0/0/0/0/101','30/30/30/0/10','0/0/0/0/0/0','100/0/0/0/0/no']:
            with self.subTest(invalid=invalid):
                with self.assertRaises(op.ValidationError):
                    op.checked_recipe(invalid,op.ROUNDING_POLICY)

    def test_user_chooses_error_not_a_fixed_cutoff(self):
        raw = '30/30/30/0/0/9.9'
        book = {'Recipes': {'A1': {'value':raw,'type':'s','formula':False}}}
        with self.assertRaises(core.RoundingAvailable) as offered:
            core.read_rectangle(book,'Recipes','A1:A1',offer_rounding=True)
        self.assertEqual(offered.exception.max_delta,D('0.1'))
        self.assertEqual(offered.exception.worst_cell['cell'],'A1')
        with self.assertRaises(op.ValidationError):
            core.read_rectangle(book,'Recipes','A1:A1',numeric_policy=op.ROUNDING_POLICY)
        with self.assertRaises(op.ValidationError):
            core.read_rectangle(book,'Recipes','A1:A1',numeric_policy=op.ROUNDING_POLICY,numeric_max_error='0.01')
        cells,_=core.read_rectangle(book,'Recipes','A1:A1',numeric_policy=op.ROUNDING_POLICY,numeric_max_error='0.1')
        self.assertEqual(sum(map(D,cells[0]['percentages'])),100)
        self.assertEqual([D(x)==0 for x in cells[0]['percentages']],[False,False,False,True,True,False])

    def test_approved_policy_bound_to_plan_and_recomputed_on_save(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            example=create(root/'example',rows=2,columns=2)
            project=example/'DO_NOT_PRINT.PRINT';book=root/'recipes.xlsx'
            raw='30.2013422818792/29.5973154362416/30.2013422818792/0/0/10.0000000000001'
            make_workbook(book,{'D4':raw,'D5':'0/0/0/0/100/0','E4':'25/0/0/0/75/0','E5':'0/25/0/0/75/0'},2,2)
            p=core.load_project(project);w=core.read_workbook(book)
            kwargs=dict(sheet='Recipes',selected_range='D4:E5',sample_name='Sample',label_container='synthetic-labels',orientation='Rows down; columns right',numeric_policy=op.ROUNDING_POLICY,numeric_max_error='0.01')
            proposal=core.propose(p,book,w,**kwargs)
            plan=core.candidate_plan(proposal)
            bad=copy.deepcopy(plan);bad.pop('numeric_policy')
            with self.assertRaises(op.ValidationError):
                op.prepare(project,book,bad)
            stricter=copy.deepcopy(plan);stricter['numeric_max_error']='0'
            stricter['review']['mapping_sha256']=op.mapping_digest(stricter)
            with self.assertRaisesRegex(op.ValidationError,'exceeds your approved maximum'):
                op.prepare(project,book,stricter)
            with self.assertRaises(op.ValidationError):
                op.prepare(project,book,bad)
            self.assertNotEqual(op.mapping_digest(bad),op.mapping_digest(plan))
            initial=op.digest(book)
            audit=core.save_candidate(project,book,proposal,root/'result')
            self.assertTrue(audit['nonmaterial_preservation_passed'])
            self.assertFalse(audit['print_ready'])
            self.assertEqual(audit['numeric_adjusted_count'],1)
            self.assertEqual(audit['numeric_adjustments'][0]['original'],raw)
            self.assertLessEqual(D(audit['numeric_max_channel_delta']),D('0.01'))
            self.assertEqual(audit['numeric_approved_max_error'],'0.01')
            self.assertEqual(initial,op.digest(book))
            saved=op.project_document(root/'result/candidate_UNVERIFIED.PRINT')
            nodes,_,_=op.index(saved)
            mapping=proposal['mapping'][0]
            self.assertTrue(op.matches_mixer(nodes[mapping['id']]['material'],op.validate_recipe(mapping['percentages'])))

            # A normal named desktop save must retain every adjustment even
            # when the optional report preference is off.
            output = root/'adjusted.PRINT'
            named = core.save_print(project,book,proposal,output)
            report = output.with_suffix('.gridcad-report.json')
            self.assertTrue(output.exists())
            self.assertEqual(json.loads(report.read_text()),named)
            self.assertEqual(named['numeric_adjustments'],audit['numeric_adjustments'])
            blocked = root/'blocked.PRINT'
            link = core.os.link
            def fail_report(source,target,*args,**kwargs):
                if str(target).endswith('.gridcad-report.json'):
                    raise PermissionError('report unavailable')
                return link(source,target,*args,**kwargs)
            with mock.patch.object(core.os,'link',side_effect=fail_report):
                with self.assertRaisesRegex(op.ValidationError,'required recipe adjustment audit'):
                    core.save_print(project,book,proposal,blocked)
            self.assertFalse(blocked.exists())
