import { useId, type CSSProperties, type ReactNode } from 'react'
import { LEVELS } from '../content'
import './LevelPicker.css'

type LevelPickerProps = { level: number; onLevelChange: (level: number) => void; children?: ReactNode }

/** The five levels as one row of buttons, with what the chosen one means under it. */
export function LevelPicker({ level, onLevelChange, children }: LevelPickerProps) {
  const groupName = useId()
  const { name, shortestNotes, triplets } = LEVELS[level - 1]
  return (
    <fieldset className="levels">
      <legend className="field-label">Difficulty</legend>
      <div className="segmented level-picker" style={{ '--level': level } as CSSProperties}>
        {LEVELS.map((option) => (
          <label key={option.number} className="segment">
            <input
              type="radio"
              className="visually-hidden"
              name={groupName}
              value={option.number}
              checked={level === option.number}
              onChange={() => onLevelChange(option.number)}
            />
            <span aria-label={`Level ${option.number}, ${option.name}`}>{option.number}</span>
          </label>
        ))}
      </div>
      <p className="level-summary" aria-live="polite">
        <strong>{name}.</strong> Shortest notes: {shortestNotes.toLowerCase()}, {triplets ? 'with' : 'without'} triplets.
      </p>
      {children}
    </fieldset>
  )
}
