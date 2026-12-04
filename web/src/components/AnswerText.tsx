import { splitAnswer } from "../citations";
import type { Citation } from "../types";

interface Props {
  answer: string;
  citations: Citation[];
  onOpen: (chunkId: number, start: number, end: number) => void;
}

export default function AnswerText({ answer, citations, onOpen }: Props) {
  return (
    <div className="answer">
      {splitAnswer(answer, citations).map((segment, index) => {
        if (segment.kind === "text") return <span key={index}>{segment.text}</span>;
        if (segment.chunkId === null) {
          return (
            <span key={index} className="cite cite-disabled" title="No stored chunk for this citation">
              {segment.label}
            </span>
          );
        }
        const chunkId = segment.chunkId;
        return (
          <button
            key={index}
            type="button"
            className="cite"
            onClick={() => onOpen(chunkId, segment.start, segment.end)}
          >
            {segment.label}
          </button>
        );
      })}
    </div>
  );
}