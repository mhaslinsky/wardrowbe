'use client';

import { useId } from 'react';
import { SELECT, SettingsRow, WIDE_SELECT } from '@/components/settings/rows';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

/** A row that picks one of a few options. */
export function ChoiceRow({ label, value, options, onChange, wide, invalid, describedBy }: {
  label: string;
  value: string;
  options: readonly { value: string; label: string }[];
  onChange: (value: string) => void;
  wide?: boolean;
  invalid?: boolean;
  describedBy?: string;
}) {
  const id = useId();
  return (
    <SettingsRow label={label} htmlFor={id} wide={wide}>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id={id} className={wide ? WIDE_SELECT : SELECT} aria-invalid={invalid} aria-describedby={describedBy}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((option) => <SelectItem key={option.value} value={option.value} className="min-h-11">{option.label}</SelectItem>)}
        </SelectContent>
      </Select>
    </SettingsRow>
  );
}
