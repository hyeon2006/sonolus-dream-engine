from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from sonolus.script.interval import Interval
from sonolus.script.vec import Vec2

from sekai.lib import connector as connector_lib
from sekai.lib.layout import HitboxTarget, tap_priority
from sekai.lib.note import NoteKind, get_attach_frac
from sekai.play import connector, input_manager, note


def finger(identifier, x, *, started=False, ended=False):
    return SimpleNamespace(id=identifier, position=Vec2(x, 0), time=1, started=started, ended=ended)


def tap(t, center):
    target = HitboxTarget(Vec2(center - 1, 0), Vec2(center + 1, 0))
    return SimpleNamespace(
        kind=NoteKind.NORM_TAP,
        target_time=t,
        hitbox=SimpleNamespace(target=target, bounds=SimpleNamespace(contains_point=lambda p: abs(p.x - center) <= 2)),
        captured_touch_id=0,
        unadjusted_input_interval=Interval(0.85, 1.15),
    )


def assign(notes, fingers):
    refs = [SimpleNamespace(get=lambda n=n: n) for n in notes]
    with (
        patch.object(note, "NoteMemory", SimpleNamespace(active_tap_input_notes=refs)),
        patch.object(input_manager, "touches", return_value=fingers),
        patch.object(input_manager, "disallow_empty"),
    ):
        input_manager.preassign_taps()


class TestDreamInput(TestCase):
    def test_attachment_progress(self):
        assert get_attach_frac(1, 1, 1) == 0.5
        assert get_attach_frac(1, 3, 1.5) == 0.25
        assert get_attach_frac(1, 3, 4) == 1

    def test_no_input(self):
        target = tap(1, 0)
        assign([target], [])
        assign([], [finger(1, 0, started=True)])
        assert target.captured_touch_id == 0

    def test_earliest_chord_first(self):
        early, late = tap(0.99, 1.9), tap(1, 0)
        assign([late, early], [finger(1, 0, started=True)])
        assert (early.captured_touch_id, late.captured_touch_id) == (1, 0)

    def test_nearest_finger_and_second_choice(self):
        left, right = tap(1, 0), tap(1, 2)
        assign([left, right], [finger(1, 0.8, started=True), finger(2, 0, started=True)])
        assert (left.captured_touch_id, right.captured_touch_id) == (2, 1)

    def test_body_precedes_margin_regardless_of_y(self):
        p = Vec2(0, 1)
        assert tap_priority(p, HitboxTarget(Vec2(-5, 0), Vec2(0.1, 0))) > tap_priority(
            p, HitboxTarget(Vec2(0.1, 1), Vec2(0.5, 1))
        )

    def test_flick_accumulates_per_finger(self):
        target = tap(1, 0)
        target.input_interval = Interval(0.9, 1.1)
        target.kind = NoteKind.NORM_TRACE_FLICK
        target.best_touch_time = note.DEFAULT_BEST_TOUCH_TIME
        target.should_complete_early_input = lambda: note.BaseNote.should_complete_early_input(target)
        target.flick_origins = note.FlickOrigins.new()
        target.complete = Mock()
        with (
            patch.object(note, "time", return_value=1),
            patch.object(note, "offset_adjusted_time", return_value=1),
            patch.object(note, "delta_time", return_value=0.01),
            patch.object(note, "touches") as touches,
            patch.object(input_manager, "disallow_empty"),
        ):
            for event in [
                finger(1, 0, started=True),
                finger(1, 0.1, ended=True),
                finger(2, 0.2),
                finger(2, 0.23),
                finger(2, 0.258),
            ]:
                touches.return_value = [event]
                note.BaseNote.handle_trace_flick_input(target)
                target.complete.assert_not_called()
            touches.return_value = [finger(2, 0.26)]
            note.BaseNote.handle_trace_flick_input(target)
            target.complete.assert_called_once()

    def test_flick_resolution_boundary(self):
        target = SimpleNamespace(kind=NoteKind.NORM_TAIL_FLICK, target_time=1, best_touch_time=1)
        with patch.object(note, "offset_adjusted_time") as clock:
            clock.return_value = 1 - 0.5 / 60
            assert not note.BaseNote.should_complete_early_input(target)
            clock.return_value += 0.0001
            assert note.BaseNote.should_complete_early_input(target)

    def test_empty_reservation_expires_after_one_frame(self):
        state = SimpleNamespace(disallowed_empty_touches=set())
        memory = SimpleNamespace(active_tap_input_notes=[])
        with patch.object(input_manager, "InputState", state), patch.object(note, "NoteMemory", memory):
            first, second = finger(1, 0), finger(2, 1)
            input_manager.disallow_empty(first)
            assert not input_manager.is_allowed_empty(first)
            assert input_manager.is_allowed_empty(second)
            input_manager.InputManager.update_sequential(None)
            assert input_manager.is_allowed_empty(first)

    def test_tick_rejects_late_frame(self):
        target = SimpleNamespace(input_interval=Interval(0.975, 1.025))
        with patch.object(note, "time", return_value=1.026), patch.object(note, "touches") as touches:
            note.BaseNote.handle_tick_input(target)
            touches.assert_not_called()

    def test_connector_release_and_reentry(self):
        info = +connector_lib.ActiveConnectorInfo
        info.last_active_time = -100
        head = SimpleNamespace(timescale_group=0, is_despawned=False)
        slide = SimpleNamespace(
            head=head,
            tail=head,
            segment_head=head,
            active_head=head,
            active_head_ref=SimpleNamespace(index=1),
            end_time=2,
            input_active_interval=Interval(1, 2),
            visual_active_interval=Interval(3, 4),
            kind=connector_lib.ConnectorKind.ACTIVE_NORMAL,
            active_connector_info=info,
            ease_type=0,
        )
        with (
            patch.object(connector, "time") as clock,
            patch.object(connector_lib, "time", clock),
            patch.object(connector, "offset_adjusted_time", clock),
            patch.object(connector, "delta_time", return_value=0.01),
            patch.object(connector, "update_timescale_group"),
            patch.object(connector, "group_hide_notes", return_value=False),
            patch.object(connector, "touches") as touches,
            patch.object(note, "compute_slide_input_bounds", return_value=info.input_bounds),
            patch.object(type(info.input_bounds), "contains_point", return_value=True),
            patch.object(input_manager, "disallow_empty") as reserve,
        ):
            clock.return_value = 1
            touches.return_value = [finger(1, 0, started=True), finger(2, 0, started=True)]
            connector.Connector.update_sequential(slide)
            assert info.is_active
            assert reserve.call_count == 2
            head.is_despawned = True
            clock.return_value = 1.01
            touches.return_value = [finger(1, 0, ended=True)]
            connector.Connector.update_sequential(slide)
            assert not info.is_active
            clock.return_value = 1.02
            touches.return_value = [finger(3, 0)]
            connector.Connector.update_sequential(slide)
            assert info.is_active
            assert info.active_start_time == 1.02
