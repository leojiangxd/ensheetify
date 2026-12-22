import { DownloadIcon } from './DownloadIcon'
import './Downloads.css'

type DownloadsProps = {
  pdfUrl: string
  midiUrl: string
  musicxmlUrl: string
  /** What to call the saved files, without an extension; left out, the server names them. */
  fileName?: string
}

export function Downloads({ pdfUrl, midiUrl, musicxmlUrl, fileName }: DownloadsProps) {
  const savedAs = (extension: string) => (fileName ? `${fileName}.${extension}` : true)
  return (
    <div className="downloads" role="group" aria-label="Download">
      <a href={pdfUrl} download={savedAs('pdf')} className="secondary compact"><DownloadIcon />PDF</a>
      <a href={midiUrl} download={savedAs('mid')} className="secondary compact"><DownloadIcon />MIDI</a>
      <a href={musicxmlUrl} download={savedAs('musicxml')} className="secondary compact"><DownloadIcon />MusicXML</a>
    </div>
  )
}
