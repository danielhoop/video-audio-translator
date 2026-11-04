"""Fixed-order, bounded overlap movement and original-region erasure."""

import copy
import unittest
from unittest.mock import patch

from PIL import Image

from video_audio_translator.visual_overlap import arrange_boxes, compose_patches, intersection


class OverlapLayoutTests(unittest.TestCase):
    def entry(self, identifier, box, *, preserved=False, erase=None):
        item = {'id': identifier, 'patch': Image.new('RGB', (box[2]-box[0], box[3]-box[1]), 'red'),
                'layout': {'bbox': box[:], 'font_size': 20, 'background': [100, 100, 100]}}
        if preserved:
            item['preserve_bbox'] = box[:]
        if erase is not None:
            item['layout']['erase_bbox'] = erase
        return item

    def test_preserved_text_without_overlays_is_not_drawn_or_erased(self):
        image = Image.new('RGB', (200, 200), 'yellow')
        item = self.entry('original', [10, 10, 90, 90], preserved=True, erase=[0, 0, 100, 100])
        before = copy.deepcopy(item['layout'])
        result, diagnostics = compose_patches(image, [item], image.size, 10)
        self.assertEqual(result.tobytes(), image.tobytes())
        self.assertEqual(diagnostics['placements'], [])
        self.assertEqual(diagnostics['preserved_ids'], ['original'])
        self.assertEqual(item['layout'], before)

    def test_partial_coverage_after_layout_activates_successive_originals(self):
        image = Image.new('RGB', (200, 200), 'yellow')
        items = [self.entry('first', [0, 0, 100, 30]),
                 self.entry('second', [0, 20, 100, 50]),
                 self.entry('target-one', [0, 55, 100, 75], preserved=True),
                 self.entry('target-two', [0, 78, 100, 98], preserved=True),
                 self.entry('untouched', [120, 120, 140, 140], preserved=True),
                 self.entry('touching-edge', [100, 0, 120, 20], preserved=True)]
        cache = {}
        with patch('video_audio_translator.visual_overlap.arrange_boxes', wraps=arrange_boxes) as arrange:
            result, diagnostics = compose_patches(image, items, image.size, 10, layout_cache=cache)
        self.assertEqual([len(call.args[0]) for call in arrange.call_args_list], [2, 3, 4])
        self.assertEqual([p['bbox'][1] for p in diagnostics['placements']], [0, 30, 60, 80])
        self.assertEqual(diagnostics['preserved_ids'], ['untouched', 'touching-edge'])
        self.assertFalse(diagnostics['remaining_overlaps'])
        self.assertEqual(result.getpixel((125, 125)), image.getpixel((125, 125)))
        repeated, cached = compose_patches(image, items, image.size, 10, layout_cache=cache)
        self.assertEqual(cached, diagnostics)
        self.assertEqual(repeated.tobytes(), result.tobytes())

    def test_full_coverage_includes_original_in_layout(self):
        image = Image.new('RGB', (200, 200), 'white')
        items = [self.entry('overlay', [0, 0, 100, 60]),
                 self.entry('original', [0, 20, 100, 40], preserved=True)]
        _, diagnostics = compose_patches(image, items, image.size, 10)
        self.assertEqual(diagnostics['placements'][1]['bbox'], [0, 60, 100, 80])
        self.assertEqual(diagnostics['preserved_ids'], [])

    def test_erase_region_also_triggers_redraw_of_original_text(self):
        image = Image.new('RGB', (200, 200), 'white')
        items = [self.entry('compact', [0, 0, 100, 20], erase=[0, 0, 100, 100]),
                 self.entry('original', [0, 70, 100, 90], preserved=True)]
        result, diagnostics = compose_patches(image, items, image.size, 10)
        self.assertEqual(len(diagnostics['placements']), 2)
        self.assertEqual(result.getpixel((50, 80)), (255, 0, 0))

    def test_layout_cache_tracks_original_geometry_and_preservation_policy(self):
        image = Image.new('RGB', (200, 200), 'white')
        items = [self.entry('overlay', [0, 0, 100, 20]),
                 self.entry('original', [0, 10, 100, 30], preserved=True)]
        # The new patch would overlap, but the actual source pixels are elsewhere.
        items[1]['preserve_bbox'] = [100, 100, 120, 120]
        cache = {}
        _, first = compose_patches(image, items, image.size, 10, layout_cache=cache)
        self.assertEqual(first['preserved_ids'], ['original'])
        items[1]['preserve_bbox'] = [0, 10, 100, 30]
        _, second = compose_patches(image, items, image.size, 10, layout_cache=cache)
        self.assertEqual(second['preserved_ids'], [])
        items[1].pop('preserve_bbox')
        compose_patches(image, items, image.size, 10, layout_cache=cache)
        self.assertEqual(len(cache), 3)

    def test_compact_patch_erases_full_source_even_without_relocation(self):
        image = Image.new('RGB', (100, 100), 'white')
        image.paste('black', (10, 10, 90, 90))
        original = image.tobytes()
        prepared = [{'id': 'compact', 'patch': Image.new('RGB', (80, 20), 'red'),
                     'layout': {'bbox': [10, 40, 90, 60], 'erase_bbox': [10, 10, 90, 90],
                                'font_size': 20, 'background': [100, 100, 100]}}]
        result, diagnostics = compose_patches(image, prepared, (100, 100), 10)
        self.assertFalse(diagnostics['placements'][0]['moved'])
        self.assertEqual(result.getpixel((20, 20)), (100, 100, 100))
        self.assertEqual(result.getpixel((20, 80)), (100, 100, 100))
        self.assertEqual(result.getpixel((20, 50)), (255, 0, 0))
        self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(image.tobytes(), original)

    def plan(self, boxes, dimensions=(200, 200), fonts=None, minimum=10):
        return arrange_boxes(boxes, dimensions, fonts or [20]*len(boxes), minimum)

    def test_vertical_group_uses_original_order_after_lower_boxes_move(self):
        boxes = [[0,0,100,100], [0,20,100,60], [0,30,100,70]]
        before = copy.deepcopy(boxes)
        plan, passes = self.plan(boxes, (200,250))
        self.assertEqual([item["bbox"] for item in plan],
                         [[0,0,100,100], [0,100,100,140], [0,140,100,180]])
        self.assertEqual(boxes, before)
        self.assertEqual([(p["axis"],p["pass"]) for p in passes],
                         [("vertical",1),("vertical",2),("horizontal",1),("horizontal",2)])

    def test_collision_chain_continues_beyond_second_pass(self):
        boxes = [[0,0,100,30], [0,20,100,50], [0,55,100,85], [0,88,100,118]]
        plan, _ = self.plan(boxes, (200,300))
        self.assertEqual([p["bbox"][1] for p in plan], [0,30,60,90])
        self.assertFalse(all(value > 0 for value in intersection(plan[2]["bbox"],plan[3]["bbox"])))
        self.assertTrue(all(p["fallback_reason"] is None for p in plan))

    def test_sample_005884_revisits_impact_after_flash_is_pushed_down(self):
        # Actual rendered geometry from the English sample, including the
        # "Comet activity" box that pushes the flash into "Impact" on pass 2.
        boxes = [[207,208,332,253], [111,245,433,284], [129,342,440,375],
                 [771,564,987,603], [756,295,1083,334], [753,353,1174,424],
                 [115,460,518,530], [755,533,1146,573], [769,162,1104,244],
                 [117,401,479,436], [754,443,1122,513], [773,475,1004,510]]
        plan, passes = self.plan(boxes, (1280,720),
                                 fonts=[37,33,27,33,33,30,29,26,34,29,29,29])
        self.assertEqual(plan[7]["bbox"], [755,548,1146,588])
        self.assertEqual(plan[3]["bbox"], [771,588,987,627])
        self.assertTrue(any(p["axis"] == "vertical" and p["pass"] > 2
                            and p["changed_boxes"] for p in passes))
        for i, left in enumerate(plan):
            self.assertIsNone(left["fallback_reason"])
            for right in plan[i+1:]:
                self.assertFalse(all(v > 0 for v in intersection(left["bbox"], right["bbox"])))

    def test_long_chain_settles_and_impossible_layout_stops(self):
        boxes = [[0, i*29, 100, i*29+30] for i in range(20)]
        plan, passes = self.plan(boxes, (200,1000))
        self.assertEqual([p["bbox"][1] for p in plan], list(range(0,600,30)))
        impossible, passes = self.plan([[0,0,100,100]]*3, (100,100), minimum=20)
        self.assertTrue(all(p["fallback_reason"] for p in impossible))
        self.assertLessEqual(len(passes), 16)

    def test_unresolved_chain_stops_at_eight_passes_per_direction(self):
        boxes = [[0,0,100,30]] + [[0, i*30-1, 100, i*30+29] for i in range(1,20)]
        plan, passes = self.plan(boxes, (200,1000))
        self.assertEqual(max(p["pass"] for p in passes), 8)
        self.assertEqual(len(passes), 16)
        self.assertTrue(any(all(v > 0 for v in intersection(a["bbox"], b["bbox"]))
                            for i, a in enumerate(plan) for b in plan[i+1:]))

    def test_horizontal_wins_equal_intersection_and_shifts_group_back_from_edge(self):
        plan, _ = self.plan([[10,10,60,60],[40,40,90,90]], (100,100))
        self.assertEqual([p["bbox"] for p in plan], [[0,10,50,60],[50,40,100,90]])

    def test_vertical_overrun_moves_whole_group_up_equally(self):
        plan, _ = self.plan([[10,70,80,100],[10,90,80,120]], (100,120))
        self.assertEqual([p["bbox"] for p in plan], [[10,60,80,90],[10,90,80,120]])

    def test_tall_group_shrinks_uniformly_without_losing_text(self):
        plan, _ = self.plan([[0,0,80,80],[0,40,80,120]], (100,120), fonts=[30,30])
        self.assertEqual([p["bbox"] for p in plan], [[0,0,60,60],[0,60,60,120]])
        self.assertEqual([p["scale"] for p in plan], [0.75,0.75])

    def test_horizontal_shrinking_is_symmetric_to_vertical(self):
        plan, _ = self.plan([[0,0,80,80],[40,0,120,80]], (120,100), fonts=[30,30])
        self.assertEqual([p["bbox"] for p in plan], [[0,0,60,60],[60,0,120,60]])

    def test_minimum_font_fallback_does_not_revert_an_independent_group(self):
        boxes = [[0,0,80,40],[0,20,80,60],[120,0,180,10],[120,5,180,15]]
        plan, _ = self.plan(boxes, (200,60), fonts=[10,10,20,20])
        self.assertEqual([p["bbox"] for p in plan[:2]], boxes[:2])
        self.assertTrue(all(p["fallback_reason"] for p in plan[:2]))
        self.assertEqual(plan[3]["bbox"], [120,10,180,20])
        self.assertIsNone(plan[3]["fallback_reason"])

    def test_composition_erases_original_regions_before_drawing_and_preserves_cache(self):
        image = Image.new("RGB", (40,30), "white")
        image.paste("black", (0,0,20,30))
        before = image.tobytes()
        prepared = [{"id":str(i), "patch":Image.new("RGB", (20,20), color),
                     "layout":{"bbox":box, "font_size":20, "background":[100,100,100]}}
                    for i,(box,color) in enumerate((([0,0,20,20],"red"),([0,10,20,30],"blue")))]
        cache = {}
        result, diagnostics = compose_patches(image, prepared, (40,30), 10, layout_cache=cache)
        self.assertEqual(result.getpixel((18,25)), (100,100,100))
        self.assertEqual(result.getpixel((5,5)), (255,0,0))
        self.assertEqual(result.getpixel((5,25)), (0,0,255))
        self.assertEqual(result.getpixel((30,25)), (255,255,255))
        self.assertFalse(diagnostics["remaining_overlaps"])
        self.assertEqual(image.tobytes(), before)
        self.assertEqual(prepared[0]["patch"].size, (20,20))
        repeated, _ = compose_patches(image, prepared, (40,30), 10, layout_cache=cache)
        self.assertEqual(repeated.tobytes(),result.tobytes())
        self.assertEqual(len(cache),1)

    def test_nonoverlapping_layout_is_unchanged(self):
        boxes = [[0,0,10,10],[10,0,20,10]]
        plan, _ = self.plan(boxes)
        self.assertEqual([p["bbox"] for p in plan],boxes)
        self.assertFalse(any(p["moved"] for p in plan))
