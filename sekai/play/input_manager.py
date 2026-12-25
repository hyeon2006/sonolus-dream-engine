from __future__ import annotations

from sonolus.script.archetype import PlayArchetype, callback
from sonolus.script.array import Array, Dim
from sonolus.script.containers import ArraySet
from sonolus.script.globals import level_memory
from sonolus.script.runtime import Touch, touches

from sekai.lib import archetype_names
from sekai.lib.layout import tap_priority
from sekai.lib.note import is_head
from sekai.play import note

INPUT_SLOTS = 16


@level_memory
class InputState:
    disallowed_empty_touches: ArraySet[int, Dim[32]]


def disallow_empty(touch: Touch):
    InputState.disallowed_empty_touches.add(touch.id)


def is_allowed_empty(touch: Touch) -> bool:
    return touch.id not in InputState.disallowed_empty_touches


class InputManager(PlayArchetype):
    name = archetype_names.INPUT_MANAGER

    @callback(order=-2)
    def update_sequential(self):
        InputState.disallowed_empty_touches.clear()
        note.NoteMemory.active_tap_input_notes.clear()

    @callback(order=-1)
    def touch(self):
        preassign_taps()


def preassign_taps():
    active = note.NoteMemory.active_tap_input_notes
    touch_count = min(INPUT_SLOTS, len(touches()))
    if not touch_count or not len(active):
        return
    active.sort(key=lambda ref: ref.get().target_time)

    input_assigned = +Array[bool, Dim[INPUT_SLOTS]]
    for i in range(touch_count):
        input_assigned[i] = not touches()[i].started

    scores = +Array[float, Dim[INPUT_SLOTS]]
    preferred = +Array[int, Dim[INPUT_SLOTS]]

    for _ in range(touch_count):
        for i in range(touch_count):
            scores[i] = 0.0
            preferred[i] = -1

        for i in range(touch_count):
            if input_assigned[i]:
                continue
            touch = touches()[i]
            for note_i in range(len(active)):
                target_note = active[note_i].get()
                if target_note.captured_touch_id != 0:
                    continue
                if not target_note.hitbox.bounds.contains_point(touch.position):
                    continue
                if touch.time not in target_note.unadjusted_input_interval:
                    continue
                if preferred[i] != -1 and target_note.target_time > active[preferred[i]].get().target_time:
                    break
                score = tap_priority(touch.position, target_note.hitbox.target)
                if preferred[i] == -1 or score > scores[i]:
                    scores[i] = score
                    preferred[i] = note_i

        any_assigned = False
        for i in range(touch_count):
            note_i = preferred[i]
            if note_i < 0:
                continue
            target_note = active[note_i].get()
            if target_note.captured_touch_id != 0:
                continue
            is_best = True
            for j in range(touch_count):
                if j == i or preferred[j] != note_i:
                    continue
                if scores[j] > scores[i] or (scores[j] == scores[i] and j < i):
                    is_best = False
                    break
            if not is_best:
                continue
            touch = touches()[i]
            disallow_empty(touch)
            target_note.captured_touch_id = touch.id
            if is_head(target_note.kind):
                for ref in active:
                    head = ref.get()
                    if head.captured_touch_id != 0 or not is_head(head.kind):
                        continue
                    if head.target_time != target_note.target_time:
                        continue
                    # Sharing requires overlap of note bodies, excluding hitbox leniency.
                    if head.lane - head.size >= target_note.lane + target_note.size:
                        continue
                    if head.lane + head.size <= target_note.lane - target_note.size:
                        continue
                    if not head.hitbox.bounds.contains_point(touch.position):
                        continue
                    if touch.time not in head.unadjusted_input_interval:
                        continue
                    head.captured_touch_id = touch.id
            input_assigned[i] = True
            any_assigned = True

        if not any_assigned:
            break
