"""Read-only interval geometry for official source LIB overlap audits."""
def minutes(value):
    return value.hour * 60 + value.minute


def intervals_overlap(start_a, end_a, start_b, end_b):
    """Half-open intervals: adjacent periods do not overlap."""
    return start_a < end_b and end_a > start_b


def occupied_intervals(entry, slots_by_template):
    """Use actual configured slots, not a presumed two-period practical."""
    slots = slots_by_template.get(entry.start_slot.template_id, [])
    index = next((i for i, slot in enumerate(slots) if slot.pk == entry.start_slot_id), None)
    if index is None or len(slots[index:index + entry.block_length]) != entry.block_length:
        raise ValueError(f'Entry {entry.pk} cannot be expanded into configured slots')
    window = slots[index:index + entry.block_length]
    return [(minutes(slot.start_time), minutes(slot.end_time), str(slot.pk)) for slot in window]


def overlapped_slot_ids(entry, lib_start, lib_end, slots_by_template):
    return [slot_id for start, end, slot_id in occupied_intervals(entry, slots_by_template)
            if intervals_overlap(start, end, lib_start, lib_end)]
