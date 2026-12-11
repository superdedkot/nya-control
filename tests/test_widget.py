import unittest
import time
from pathlib import Path
from types import SimpleNamespace

from src.plugin import NyaControl


class WidgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_card_is_sent_on_the_wire(self):
        page, card = [item.to_proto() for item in await NyaControl().get_ui_contributions()]
        self.assertEqual(page.slot, 'page.custom')
        self.assertEqual(card.slot, 'desktop.widget')
        self.assertTrue(card.HasField('desktop_widget'))
        self.assertTrue(card.desktop_widget.repeatable)
        formats = card.desktop_widget.formats
        self.assertEqual([item.id for item in formats], ['compact', 'list'])
        details, = card.desktop_widget.surfaces
        self.assertEqual((details.id, details.kind), ('details', 'modal'))
        self.assertEqual({field.id for field in card.desktop_widget.config_fields},
                         {'layout', 'fps', 'frame', 'cpu', 'process', 'ram', 'cores', 'gpu', 'vram', 'clocks'})
        ui = Path(__file__).resolve().parents[1] / 'ui'
        for item in [*formats, details]:
            self.assertTrue((ui / item.url).is_file())

    async def test_widget_can_read_existing_snapshot(self):
        from astra_plugin_sdk.capability_types import WidgetContext

        sample = {'fps': {'value': 60}}
        plugin = NyaControl(SimpleNamespace(snapshot=lambda: sample))
        self.assertEqual(await plugin.handle_widget_ui_call(
            'snapshot', '{}', WidgetContext(widget_id='monitor', active=True)), sample)

    async def test_widget_metrics_include_all_cores_and_adapters_only_while_fresh(self):
        data = dict(at=time.time(), fps={'value': 60, 'frameMs': 16.7},
                    threads=[{'core': 0, 'thread': 0, 'usage': 23},
                             {'core': 1, 'thread': 0, 'usage': 56}],
                    cards=[{'name': name, 'usage': 45, 'engines': [{}]}
                           for name in ('GPU 1', 'GPU 2')])
        plugin = NyaControl(SimpleNamespace(overlay_snapshot=lambda: data))
        result = await plugin.handle_ui_call('widget_snapshot', '{}')
        self.assertEqual(result['fps'], 60)
        self.assertEqual(result['groups']['cores'], ['Ядро 1: T1 23%', 'Ядро 2: T1 56%'])
        self.assertEqual(len(result['groups']['gpu']), 2)
        self.assertIn('16.7 мс', result['groups']['frame'][0])
        data['at'] -= 60
        result = await plugin.handle_ui_call('widget_snapshot', '{}')
        self.assertFalse(result['fresh'])
        self.assertIsNone(result['fps'])
        self.assertEqual(result['groups'], {})