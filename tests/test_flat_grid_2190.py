"""Synthetic storage/geometry regressions, not native PRINT evidence."""
import copy
from decimal import Decimal as D
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import desktop_core as core
from tools.make_desktop_examples import create, make_workbook

op = core.op


class FlatGrid2190Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        generated = create(self.base / 'invented', rows=3, columns=4)
        self.project = self.base / 'DO_NOT_PRINT_flat.PRINT'
        self.book = self.base / 'recipes.xlsx'
        self.doc = op.project_document(generated / 'DO_NOT_PRINT.PRINT')
        self.doc['version'] = copy.deepcopy(op.SOURCE_VERSION_2190)
        root = self.doc['project']['rootOccurrences'][0]
        root['children'] = [n for n in root['children'] if not n['children']]
        for n in [root, *root['children']]:
            n['properties'].pop('orientation')
            if n is not root:
                n['name'] = 'Unique tile ' + n['id']
                n['transform'][3], n['transform'][7] = n['transform'][7], -n['transform'][3]
        ids = {n['id'] for n in root['children']}
        self.doc['project']['trays'][0]['trayBodies'] = [
            b for b in self.doc['project']['trays'][0]['trayBodies'] if b['occurrence'] in ids]
        for b in self.doc['project']['trays'][0]['trayBodies']:
            b['transform'][0], b['transform'][1], b['transform'][4], b['transform'][5] = D('.1'), 0, 0, D('.1')
            b['composeTransform'][3] = D('.01')
        self.doc['project']['tessellationMap'] = {
            k:v for k,v in self.doc['project']['tessellationMap'].items() if k in ids}
        self.original = generated / 'DO_NOT_PRINT.PRINT'
        self.write(self.doc)
        make_workbook(self.book, {core.address(r+4,c+4): f'{r*10+c}/0/0/0/{100-r*10-c}/0'
                                  for r in range(2) for c in range(3)}, 2, 3)

    def write(self, doc):
        with zipfile.ZipFile(self.original) as source, zipfile.ZipFile(self.project, 'w') as dest:
            for info in source.infolist():
                dest.writestr(info, op.exact_json(doc) if info.filename == 'project.json' else source.read(info))

    def test_interior_geometry_group_preserves_border_and_readback(self):
        project = core.load_project(self.project)
        self.assertEqual(project['profile'], core.PROFILE_2190)
        group = 'Geometry grid: exclude top row + left column (2 x 3)'
        self.assertEqual(len(project['groups'][group]), 6)
        self.assertEqual(len(project['groups']['Geometry grid: full (3 x 4)']), 12)
        self.assertEqual(len([n for n in project['groups'] if n.startswith('Geometry grid: exclude')]), 4)
        proposal = core.propose(project, self.book, core.read_workbook(self.book),
                                'Recipes', 'D4:F5', group, core.NO_LABELS,
                                'Rows down; columns right')
        self.assertEqual(proposal['plan']['placement_profile'], op.REVIEWED_ID_PROFILE_2190)
        self.assertEqual(proposal['plan']['source_version'], op.SOURCE_VERSION_2190)
        self.assertEqual(proposal['preserved_count'], 6)
        self.assertEqual({m['cell']: m['id'] for m in proposal['mapping']},
                         {core.address(r+4,c+4): f'synthetic-sample-{r+2}-{c+2}'
                          for r in range(2) for c in range(3)})
        audit = core.save_candidate(self.project, self.book, proposal, self.base/'output')
        saved = op.project_document(self.base/'output'/'candidate_UNVERIFIED.PRINT')
        self.assertTrue(audit['nonmaterial_preservation_passed'])
        self.assertFalse(audit['print_ready'])
        self.assertEqual(audit['changed_count'], 6)
        nodes, _, bodies = op.index(saved)
        original_nodes, _, original_bodies = op.index(self.doc)
        for oid in proposal['plan']['preserve_occurrence_ids']:
            self.assertEqual(nodes[oid], original_nodes[oid])
            self.assertEqual(bodies[oid], original_bodies[oid])

    def test_version_and_linear_storage_forms_remain_bound(self):
        nodes, _, bodies = op.index(self.doc)
        with self.assertRaises(op.ValidationError):
            op.placement(self.doc, nodes, bodies, op.REVIEWED_ID_PROFILE)
        for mutation in ('version', 'rotation', 'differential_compose', 'scale'):
            with self.subTest(mutation=mutation):
                doc = copy.deepcopy(self.doc)
                nodes, _, bodies = op.index(doc)
                body = next(iter(bodies.values()))
                if mutation == 'version':
                    doc['version']['applicationVersion'] = '1.119.12.9999'
                elif mutation == 'rotation':
                    body['transform'][1] = D('.1')
                elif mutation == 'differential_compose':
                    body['composeTransform'][3] = D('.02')
                else:
                    next(iter(nodes.values()))['occurrenceScaling'] = D('1')
                with self.assertRaises(op.ValidationError):
                    op.placement(doc, nodes, bodies, op.REVIEWED_ID_PROFILE_2190)

    def test_incomplete_grid_is_not_automatically_grouped(self):
        doc = copy.deepcopy(self.doc)
        root = doc['project']['rootOccurrences'][0]
        oid = root['children'].pop()['id']
        doc['project']['trays'][0]['trayBodies'] = [
            b for b in doc['project']['trays'][0]['trayBodies'] if b['occurrence'] != oid]
        self.write(doc)
        project = core.load_project(self.project)
        self.assertNotIn(core.NO_LABELS, project['containers'])
        self.assertFalse(any(n.startswith('Geometry grid:') for n in project['groups']))
