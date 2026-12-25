import { Link } from "react-router-dom";
import type { ChatMessage } from "../api";
import { AlertCard } from "./AlertCard";
import { ChangeCard } from "./ChangeCard";
import { MatchPicker } from "./MatchPicker";
import { stamp } from "./values";

type Props = {
  message: ChatMessage;
  onChanged: () => void;
  onPick: (messageId: string, deviceId: string) => Promise<void>;
  onUndo: (activityId: string) => Promise<void>;
};

/** One message: an alert, Chris's words, or an answer with its sources and changes. */
export function MessageItem({ message, onChanged, onPick, onUndo }: Props) {
  const mine = message.author === "chris";
  return (
    <li className={`msg${mine ? " me" : ""}`}>
      <div className="who">
        {mine ? "You" : "Outpost"}, {stamp(message.at)}
      </div>
      {message.kind === "alert" ? (
        <AlertCard text={message.text} alert={message.alert} onChanged={onChanged} />
      ) : (
        <div className="bubble">
          {message.text}
          {message.kind === "first_scan" && (
            <div className="actions">
              <Link className="button" to="/review">
                Review them
              </Link>
            </div>
          )}
          {message.changes.map((change) => (
            <ChangeCard key={change.activityId} change={change} onUndo={onUndo} />
          ))}
          {message.matches && (
            <MatchPicker matches={message.matches} onPick={(deviceId) => onPick(message.id, deviceId)} />
          )}
          {message.sources.length > 0 && (
            <div className="src">
              From:{" "}
              {message.sources.map((source, index) => (
                <span key={`${source.link} ${source.label}`}>
                  {index > 0 && ", "}
                  <Link to={source.link}>{source.label}</Link>
                </span>
              ))}
              .
            </div>
          )}
        </div>
      )}
    </li>
  );
}
