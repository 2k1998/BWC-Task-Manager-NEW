import type { ScheduleBlock } from '@/lib/types';

/** Border-first styling per the BWC design system. */
export function blockColorClasses(block: ScheduleBlock): string {
  if (block.source === 'external') {
    return 'bg-gray-100 border-gray-300 text-gray-600';
  }
  if (block.source === 'task') {
    return 'bg-orange-50 border-orange-300 text-orange-800';
  }
  if (block.source === 'event') {
    return 'bg-purple-50 border-purple-300 text-purple-800';
  }
  // Meetings, colored by status.
  if (block.status === 'pending') {
    return 'bg-yellow-50 border-yellow-400 text-yellow-800';
  }
  if (block.status === 'discuss') {
    return 'bg-blue-50 border-blue-400 text-blue-800';
  }
  return 'bg-[#D1AE62]/15 border-[#D1AE62] text-[#342C19]';
}

export function isSameLocalDay(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

/** Blocks overlapping the local day, split into all-day and timed lists. */
export function blocksForDay(blocks: ScheduleBlock[], day: Date) {
  const dayStart = new Date(day.getFullYear(), day.getMonth(), day.getDate());
  const dayEnd = new Date(dayStart.getTime() + 24 * 60 * 60 * 1000);
  const overlapping = blocks.filter((block) => {
    const start = new Date(block.start_at);
    const end = new Date(block.end_at);
    return start < dayEnd && end > dayStart;
  });
  return {
    allDay: overlapping.filter((b) => b.is_all_day),
    timed: overlapping.filter((b) => !b.is_all_day),
  };
}
