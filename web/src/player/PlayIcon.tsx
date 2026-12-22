import './PlayIcon.css'

export function PlayIcon({ playing }: { playing: boolean }) {
  return (
    <svg className="play-icon" viewBox="0 0 16 16" aria-hidden="true">
      {playing ? <path d="M4 2.5h3v11H4zM9 2.5h3v11H9z" /> : <path d="M4.5 2.2v11.6L13.5 8z" />}
    </svg>
  )
}
