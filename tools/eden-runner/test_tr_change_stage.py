"""Offline Change Stage and stage-select refusal tests."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fake_clock
import native_picker
import routes
import test_native_picker as recorded
from test_setup_calls import MenuReplay


class StageGrid(MenuReplay):
    def __init__(self, ctx, *, columns=5, drop_move=False, wrong_stage=False, wrong_settings=False, form='normal'):
        super().__init__()
        self.ctx = ctx
        self.columns = columns
        self.rows = 8 if columns == 5 else 4
        self.page = 0
        self.cell = 0
        self.stage_window = None
        self.drop_move = drop_move
        self.wrong_stage = wrong_stage
        self.wrong_settings = wrong_settings
        self.event = None
        self.settings = {'stage_preferences': {'rotation_forms': ['normal'] * 117}}
        self.settings['stage_preferences']['rotation_forms'][41] = form
        self.cells = [None] + [308] + [item['id'] for item in routes.tables()['sss_training_tiles'][1:]]
        self.menu.update({'row': 'Change Stage', 'row_id': 'change_stage', 'action': 'change_stage',
                          'group': '-1', 'focus': 'fighters_stages/-/4/change_stage'})
        self.menu.pop('grid', None)

    def finish(self):
        self.stage_window = None

    def mark_training_stage(self, before, cap):
        if before.values['editor.sel'] != str(self.cell):
            raise AssertionError('stage fence did not use the current grid')
        self.stage_window = object()

    def training_stage(self, cap):
        if self.stage_window is None:
            raise RuntimeError('stage fence was cleared before event replay')
        if self.event is None:
            raise RuntimeError('no modelled stage event')
        return self.event

    def send(self, segment, until=None):
        self.actions.append(segment)
        self.menu['ack'] = str(int(self.menu['ack']) + 1)
        if segment == 'tap-a1':
            if self.menu['depth'] == '0':
                self.menu.update({'depth': '1', 'editor.sel': '0'})
                return
            stage = self.cells[self.page * self.columns * self.rows + self.cell]
            self.settings['stage_preferences'].update({'direct_stage': 0 if self.wrong_settings else stage,
                                                       'direct_form': 'normal'})
            self.event = (0 if self.wrong_stage else stage,
                          {'sequence': 11, 'frame': 101, 'wall_ms': 1001, 'boot': self.boot})
            self.menu['open'] = '0'
            with self.writer_log.open('a') as log:
                log.write('[TrainingRooms] settings.json written by the writer thread frame=1 wall=1\n')
            return
        if segment in ('tap-l1', 'tap-r1'):
            pages = (len(self.cells) + self.columns * self.rows - 1) // (self.columns * self.rows)
            self.page = (self.page + (1 if segment == 'tap-r1' else -1)) % pages
            length = min(self.columns * self.rows, len(self.cells) - self.page * self.columns * self.rows)
            self.cell = min(self.cell, length - 1)
        elif segment.startswith('main-menu-'):
            direction = segment.removeprefix('main-menu-')
            if self.drop_move and direction == 'right':
                self.drop_move = False
            else:
                row, col = divmod(self.cell, self.columns)
                length = min(self.columns * self.rows, len(self.cells) - self.page * self.columns * self.rows)
                for _ in range(max(self.columns, self.rows)):
                    if direction == 'up':
                        row = (row - 1) % self.rows
                    elif direction == 'down':
                        row = (row + 1) % self.rows
                    elif direction == 'left':
                        col = (col - 1) % self.columns
                    elif direction == 'right':
                        col = (col + 1) % self.columns
                    else:
                        raise AssertionError(direction)
                    candidate = row * self.columns + col
                    if candidate < length:
                        self.cell = candidate
                        break
        else:
            raise AssertionError(segment)
        self.menu['editor.sel'] = str(self.cell)


class AdverseStageGrid(StageGrid):
    def __init__(self, ctx, mode):
        super().__init__(ctx)
        self.mode = mode
        self.closed_rev = None
        self.moved_without_ack = False

    def send(self, segment, until=None):
        if self.mode.startswith('opening_') and segment == 'tap-a1' and not self.actions:
            if self.mode == 'opening_grid':
                ack = self.menu['ack']
                super().send(segment, until)
                self.menu['ack'] = ack
            else:
                self.actions.append(segment)
                if self.mode == 'opening_closed':
                    self.menu.update({'open': '0', 'depth': '0', 'editor.sel': '-1'})
            return
        if self.mode == 'source_lost' and segment == 'tap-a1' and self.menu['depth'] == '1':
            self.actions.append(segment)
            self.menu.update({'open': '0', 'depth': '0', 'editor.sel': '-1'})
            return
        if self.mode in ('source_lost', 'opening_closed') and self.menu['open'] == '0':
            self.actions.append(segment)
            raise RuntimeError('sent into closed menu')
        if self.mode == 'move_without_ack' and segment == 'main-menu-right':
            if self.moved_without_ack:
                self.actions.append(segment)
                raise RuntimeError('retried a changed grid source')
            ack = self.menu['ack']
            super().send(segment, until)
            self.menu['ack'] = ack
            self.moved_without_ack = True
            return
        super().send(segment, until)

    def read(self, provider, cap):
        routes.time.sleep(.025)
        if self.mode == 'stable_closed' and provider == 'tr.menu' and self.menu['open'] == '0':
            if self.closed_rev is None:
                self.closed_rev = self.rev + 1
            return recorded.snapshot(provider, self.closed_rev, self.menu)
        return super().read(provider, cap)


class StageSelectReplay:
    def __init__(self):
        self.actions = []
        self.rev = 0

    def arm(self, provider, cap):
        pass

    def read(self, provider, cap):
        self.rev += 1
        if provider == 'ssbu.ui':
            return recorded.native(self.rev, screen='stage_select', focus='stage_select',
                                   **{'screen.context': 'training'})
        grid = 'sss.9892b3a32e5c0164'
        return recorded.snapshot(provider, self.rev, {
            'screen': 'sss', 'focus': 'sss.grid.normal', 'layout': grid, 'grid': grid,
            'at': '0', 'hovered': '0', 'settled': '1', 'generation': '2', 'ack': '0',
            'applied': '0', 'controller': '0', 'seat': '0', 'carried': 'none', 'local.token': 'none',
            'kind': '308', 'name': 'Training', 'form': 'normal',
            **dict.fromkeys(('ack.result', 'result', 'direction', 'from', 'to', 'settled.ack'), 'unknown'),
        })

    def send(self, segment, until=None):
        self.actions.append(segment)
        raise RuntimeError(f'an input was sent: {segment}')

    def finish(self):
        pass

    def log(self, evidence):
        pass


class ChangeStageTests(unittest.TestCase):
    def setUp(self):
        fake_clock.install(self, routes, native_picker)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.log = self.root / 'bridge.log'
        self.log.write_text('')
        self.ctx = SimpleNamespace(runner=SimpleNamespace(routes_expect={}, out=str(self.root)), on='s',
                                   row_dir=str(self.root), instance={'bridge_log': str(self.log)},
                                   check_stop=lambda: None)

    def run_stage(self, io, stage):
        io.writer_log = self.log
        with patch.object(routes, 'BridgePickerIO', return_value=io), \
             patch.object(routes, '_current_settings', side_effect=lambda *a, **k: copy.deepcopy(io.settings)), \
             patch.object(routes, '_fetch_settings', side_effect=lambda *a, **k: json.dumps(io.settings).encode()):
            return routes.tr_change_stage(self.ctx, stage, cap=10)

    def assert_success(self, columns, stage, actions, stage_id, page, cell):
        io = StageGrid(self.ctx, columns=columns)
        result = self.run_stage(io, stage)
        self.assertEqual(io.actions, actions)
        verified = result['verified']
        self.assertEqual(verified['stage_id'], stage_id)
        self.assertEqual(verified['stage_event'], io.event[1])
        self.assertEqual((verified['direct_stage'], verified['direct_form']), (stage_id, 'normal'))
        self.assertEqual(verified['grid'], {'columns': columns, 'page': page, 'cell': cell})
        self.assertEqual(json.loads((self.root / 'routes-expect.json').read_text())['stage_id'], stage_id)
        self.assertEqual(json.loads((self.root / 'routes-tr-change-stage.json').read_text()), result)
        self.assertEqual(io.menu['open'], '0')
        return io

    def test_docked_ps2(self):
        self.assert_success(5, 'Pokémon Stadium 2',
                            ['tap-a1', 'main-menu-down', 'tap-r1', 'main-menu-up',
                             'main-menu-right', 'main-menu-right', 'tap-a1'], 107, 1, 2)

    def test_handheld_ps2(self):
        self.assert_success(4, 'Pokémon Stadium 2',
                            ['tap-a1', 'main-menu-down', 'tap-r1', 'tap-r1',
                             'main-menu-down', 'main-menu-right', 'main-menu-right', 'tap-a1'], 107, 2, 10)

    def test_docked_battlefield(self):
        self.assert_success(5, 'Battlefield',
                            ['tap-a1', 'main-menu-down', 'main-menu-up', 'main-menu-right',
                             'main-menu-right', 'tap-a1'], 0, 0, 2)

    def test_docked_training(self):
        self.assert_success(5, 'Training',
                            ['tap-a1', 'main-menu-down', 'main-menu-up', 'main-menu-right', 'tap-a1'],
                            308, 0, 1)

    def test_grid_pages_wrap_and_clamp_then_skip_empty_cells(self):
        io = StageGrid(self.ctx)
        io.menu['depth'] = '1'
        io.cell = 39
        io.send('tap-l1')
        self.assertEqual((io.page, io.cell, io.menu['editor.sel']), (2, 36, '36'))
        io.send('main-menu-down')
        self.assertEqual((io.page, io.cell, io.menu['editor.sel']), (2, 1, '1'))
        io.send('tap-r1')
        self.assertEqual((io.page, io.cell, io.menu['editor.sel']), (0, 1, '1'))

    def test_unexpected_cell_stops_before_final_a(self):
        io = StageGrid(self.ctx, drop_move=True)
        with self.assertRaisesRegex(RuntimeError, '(?i)predicted.*(seen|saw)'):
            self.run_stage(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions.count('tap-a1'), 1)
        self.assertEqual(io.actions[-1], 'main-menu-right')

    def test_closed_menu_without_ack_never_gets_a_second_commit(self):
        io = AdverseStageGrid(self.ctx, 'source_lost')
        try:
            with self.assertRaisesRegex(RuntimeError, 'source changed without its ACK'):
                self.run_stage(io, 'Pokémon Stadium 2')
        finally:
            self.assertEqual(io.actions.count('tap-a1'), 2)
            self.assertEqual(io.actions, ['tap-a1', 'main-menu-down', 'tap-r1', 'main-menu-up',
                                          'main-menu-right', 'main-menu-right', 'tap-a1'])
            self.assertFalse((self.root / 'routes-expect.json').exists())

    def test_opening_a_is_not_repeated_after_its_row_is_gone(self):
        for mode in ('opening_closed', 'opening_grid'):
            with self.subTest(mode=mode):
                io = AdverseStageGrid(self.ctx, mode)
                with self.assertRaises(RuntimeError) as error:
                    self.run_stage(io, 'Pokémon Stadium 2')
                self.assertEqual(io.actions, ['tap-a1'])
                self.assertRegex(str(error.exception), 'source changed without its ACK')
                self.assertIsNone(io.event)
                self.assertFalse((self.root / 'routes-expect.json').exists())

    def test_dropped_opening_a_retries_on_the_same_change_stage_row(self):
        io = AdverseStageGrid(self.ctx, 'opening_dropped')
        result = self.run_stage(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions[:3], ['tap-a1', 'tap-a1', 'main-menu-down'])
        self.assertEqual(result['verified']['stage_id'], 107)

    def test_ack_that_already_closed_the_menu_needs_no_second_revision(self):
        io = AdverseStageGrid(self.ctx, 'stable_closed')
        result = self.run_stage(io, 'Pokémon Stadium 2')
        self.assertEqual(result['verified']['stage_id'], 107)
        self.assertEqual((result['verified']['direct_stage'], result['verified']['direct_form']), (107, 'normal'))
        self.assertEqual(json.loads((self.root / 'routes-expect.json').read_text())['stage_id'], 107)
        self.assertIsNotNone(io.closed_rev)

    def test_grid_move_whose_source_changes_without_ack_is_not_retried(self):
        io = AdverseStageGrid(self.ctx, 'move_without_ack')
        try:
            with self.assertRaisesRegex(RuntimeError, 'source changed without its ACK'):
                self.run_stage(io, 'Pokémon Stadium 2')
        finally:
            self.assertEqual(io.actions.count('main-menu-right'), 1)
            self.assertEqual(io.actions[-1], 'main-menu-right')
            self.assertEqual(io.actions.count('tap-a1'), 1)
            self.assertFalse((self.root / 'routes-expect.json').exists())

    def test_wrong_loaded_stage_does_not_remember(self):
        io = StageGrid(self.ctx, wrong_stage=True)
        path = self.root / 'routes-expect.json'
        path.write_text('{"stage_id": 3, "stage": "Final Destination"}\n')
        before = path.read_bytes()
        with self.assertRaisesRegex(RuntimeError, r"loaded stage 0; expected 107"):
            self.run_stage(io, 'Pokémon Stadium 2')
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.ctx.runner.routes_expect, {})

    def test_wrong_settings_do_not_remember(self):
        io = StageGrid(self.ctx, wrong_settings=True)
        with self.assertRaisesRegex(RuntimeError, 'settings differ'):
            self.run_stage(io, 'Pokémon Stadium 2')
        self.assertFalse((self.root / 'routes-expect.json').exists())

    def test_non_normal_form_refused_before_input(self):
        io = StageGrid(self.ctx, form='omega')
        with self.assertRaisesRegex(RuntimeError, "as 'omega'"):
            self.run_stage(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, [])

    def test_unknown_stage_refused_before_input(self):
        io = StageGrid(self.ctx)
        with self.assertRaises(KeyError):
            self.run_stage(io, 'Not a stage')
        self.assertEqual(io.actions, [])

    def test_bad_column_count_stops_before_page_or_cell_movement(self):
        io = StageGrid(self.ctx, columns=3)
        with self.assertRaisesRegex(RuntimeError, '(?i)(column|width)'):
            self.run_stage(io, 'Pokémon Stadium 2')
        self.assertEqual(io.actions, ['tap-a1', 'main-menu-down'])

    def test_stage_cells(self):
        for name, cell in (('Training', 1), ('Battlefield', 2), ('Final Destination', 5),
                           ('Pokémon Stadium 2', 42)):
            with self.subTest(name=name):
                self.assertEqual(routes.tr_stage_cell(routes.stage_entry(name)), cell)

    def test_pick_stage_refuses_unidentified_before_input(self):
        io = StageSelectReplay()
        with patch.object(routes, 'BridgePickerIO', return_value=io):
            try:
                with self.assertRaisesRegex(RuntimeError, 'tr_change_stage'):
                    routes.pick_stage(self.ctx, 'Pokémon Stadium 2', topology=routes.library_topology('sss-training'))
            finally:
                self.assertEqual(io.actions, [], 'an input was sent')

    def test_reach_training_starts_first_phase_for_unidentified_stage(self):
        io = StageSelectReplay()
        def start_phase(*args, **kwargs):
            io.actions.append('main-menu-down')
            raise AssertionError('first phase reached')
        state = recorded.native(1, screen='main_menu', focus='main_menu',
                                **{'screen.context': 'training', 'focus.source': 'native'})
        with patch.object(routes, 'BridgePickerIO', return_value=io), \
             patch.object(routes.native_picker, 'wait_sample', return_value=state), \
             patch.object(routes, 'back_to_main', side_effect=start_phase), \
             patch.object(routes, 'main_to_stage', side_effect=start_phase):
            with self.assertRaisesRegex(AssertionError, 'first phase reached'):
                routes.reach_training(self.ctx, 'Mario', stage='Pokémon Stadium 2', cap=1)
            self.assertEqual(io.actions, ['main-menu-down'])

    def test_pick_stage_hw_checks_switch_for_unidentified_stage(self):
        with patch.object(routes, '_need_switch', side_effect=AssertionError('input path reached')):
            with self.assertRaisesRegex(AssertionError, 'input path reached'):
                routes.pick_stage_hw(self.ctx, 'Pokémon Stadium 2')


if __name__ == '__main__':
    unittest.main()
