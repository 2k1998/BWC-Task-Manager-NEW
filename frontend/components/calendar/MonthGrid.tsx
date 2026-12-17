'use client';

import { addDays, endOfMonth, endOfWeek, format, startOfMonth, startOfWeek } from 'date-fns';
import type { ScheduleBlock } from '@/lib/types';
import { blockColorClasses, blocksForDay, isSameLocalDay } from './calendarUtils';

interface MonthGridProps {
  monthDate: Date;
  blocks: ScheduleBlock[];
  onDayClick: (day: Date) => void;
  onBlockClick: (block: ScheduleBlock) => void;
}

export default function MonthGrid({ monthDate, blocks, onDayClick, onBlockClick }: MonthGridProps) {
  const gridStart = startOfWeek(startOfMonth(monthDate), { weekStartsOn: 1 });
  const gridEnd = endOfWeek(endOfMonth(monthDate), { weekStartsOn: 1 });
  const days: Date[] = [];
  for (let day = gridStart; day <= gridEnd; day = addDays(day, 1)) {
    days.push(day);
  }
  const now = new Date();
  const weekdayLabels = Array.from({ length: 7 }, (_, i) => format(addDays(gridStart, i), 'EEE'));

  return (
    <div className="bg-white border border-gray-200 rounded-lg overflow-hidden">
      <div className="grid grid-cols-7 border-b border-gray-200">
        {weekdayLabels.map((label) => (
          <div key={label} className="px-2 py-2 text-center text-xs text-gray-500 uppercase">
            {label}
          </div>
        ))}
      </div>
      <div className="grid grid-cols-7">
        {days.map((day) => {
          const { allDay, timed } = blocksForDay(blocks, day);
          const dayBlocks = [...allDay, ...timed];
          const inMonth = day.getMonth() === monthDate.getMonth();
          return (
            <div
              key={day.toISOString()}
              onClick={() => {
                const slot = new Date(day);
                slot.setHours(9, 0, 0, 0);
                onDayClick(slot);
              }}
              className={`min-h-24 border-b border-r border-gray-100 p-1.5 cursor-pointer hover:bg-[#D1AE62]/5 ${
                inMonth ? '' : 'bg-gray-50/70'
              }`}
            >
              <p
                className={`text-xs font-medium mb-1 ${
                  isSameLocalDay(day, now)
                    ? 'inline-flex items-center justify-center w-5 h-5 rounded-full bg-[#D1AE62] text-white'
                    : inMonth
                    ? 'text-gray-900'
                    : 'text-gray-400'
                }`}
              >
                {format(day, 'd')}
              </p>
              <div className="space-y-1">
                {dayBlocks.slice(0, 3).map((block) => (
                  <button
                    key={`${block.source}-${block.id}-${day.toISOString()}`}
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onBlockClick(block);
                    }}
                    className={`w-full text-left truncate text-[11px] border rounded px-1.5 py-0.5 ${blockColorClasses(block)}`}
                  >
                    {!block.is_all_day ? (
                      <span className="opacity-75">{format(new Date(block.start_at), 'HH:mm')} </span>
                    ) : null}
                    {block.title}
                  </button>
                ))}
                {dayBlocks.length > 3 ? (
                  <p className="text-[10px] text-gray-400 px-1">+{dayBlocks.length - 3}</p>
                ) : null}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
