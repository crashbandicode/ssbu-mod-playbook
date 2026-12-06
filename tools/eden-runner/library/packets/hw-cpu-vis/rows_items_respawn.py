"""Physical-length inputs from the Battlefield Give item and respawn comparisons."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from native import (action_positions, menu, observe, require, reset, restoring, roles,
                    state, taking, tap, tap_menu)
import routes


def give_items(ctx):
    read = lambda: roles(ctx)
    with taking(ctx, 'character-items', 130) as (proof, mark):
        try:
            for name, index, downs, rights in (('Daisy: Bob-omb', 7, 1, 2), ('Wario: Bike', 38, 7, 3)):
                reset(ctx, read)
                routes.tr_goto(ctx, page='fighters_stages', path=['character_item_grant'])
                here = tap_menu(ctx, menu(ctx), 'tap-a1')
                require(here.values.get('editor.sel') == '0', 'Give item did not open on its first cell')
                for direction in ('down',) * downs + ('right',) * rights:
                    here = tap_menu(ctx, here, 'main-menu-' + direction)
                require(here.values.get('editor.sel') == str(index), f'Give item did not reach {name} at {index}')
                if name == 'Wario: Bike':
                    proof['bike_tile'] = {'selection': here.values['editor.sel'],
                                          'still': str(ctx.shot('wario-bike-tile'))}
                tap_menu(ctx, here, 'tap-a1')
                routes.tr_close(ctx)
                proof[name] = state(ctx, 'tr.menu', {'open': '0', 'notice.header': 'Character Item',
                                                     'notice.body': name}, cap=14)
                if name == 'Wario: Bike':
                    proof['bike_notice_still'] = str(ctx.shot('wario-bike-notice'))
                mark(name + ' in hand')
                tap(ctx, 'a', 88)
                time.sleep(1.4)
                if name == 'Wario: Bike':
                    mark('Thrown bike settles on the floor')
        finally:
            routes.tr_close(ctx)
            proof['restored'] = reset(ctx, read)
    return proof


def respawn_result(samples, platform):
    p1 = [pair[0] for pair in samples]
    death = next((i for i, fighter in enumerate(p1) if fighter['status'] == 470 and fighter['y'] < 0), None)
    require(death is not None, 'no fenced P1 blast-zone KO')
    after = p1[death + 1:]
    if platform:
        rested = [v for v in after if v['x'] == 0 and v['y'] == 70 and v['status'] == 182]
        require(len(rested) >= 2 and rested[-1]['frame'] > rested[0]['frame'],
                'revival did not stay on the centre platform at y=70')
    else:
        landed = next((i for i, v in enumerate(after) if v['status'] == 22 and v['situation'] == 0), None)
        require(landed is not None and any(v['status'] == 14 for v in after[:landed]), 'no fall and landing after KO')
        rested = [v for v in after[landed+1:] if v['status'] == 0 and v['situation'] == 0
                  and (v['x'], v['y']) == (after[landed]['x'], after[landed]['y'])]
        require(rested and rested[-1]['x'] == 0 and 0 < rested[-1]['y'] < 70,
                'P1 did not return to idle on the stage below the revival platform')
    return {'ko': p1[death], 'rest': rested[-1]}


def respawn(ctx):
    with taking(ctx, 'respawn-platform', 135) as (proof, mark), restoring(ctx, proof) as adjust:
        adjust('save_state_autoload', (1,), 'toggle', 'saves')
        for label, bit in (('on', 0), ('off', 1)):
            adjust('respawn_invincibility', (bit,), 'toggle', 'fighters_stages')
            routes.tr_close(ctx)
            start = reset(ctx, lambda: roles(ctx))
            require(start[0]['x'] == -40 and start[0]['situation'] == 0,
                    'KO control needs the original left-hand Battlefield spawn')
            read = lambda: action_positions(ctx, start)
            samples = proof['samples'][label] = [read()]
            try:
                for x, ms in ((-1, 1550), (0, 135), (-1, 1350)):
                    ctx.call('input.stick', {'stick': 'left', 'x': x, 'y': 0, 'lease_ms': ms})
                    observe(ctx, samples, read, ms / 1000)
            finally:
                ctx.call('input.stick', {'stick': 'left', 'x': 0, 'y': 0, 'lease_ms': 100})
            observe(ctx, samples, read, 5)
            proof[label] = respawn_result(samples, bit == 0)
            mark('Respawn on platform ' + label)
        require(proof['on']['ko']['y'] == proof['off']['ko']['y'],
                'the two KO paths did not reach the same Battlefield blast height')
        proof['reset'] = reset(ctx, lambda: roles(ctx))
    return proof
