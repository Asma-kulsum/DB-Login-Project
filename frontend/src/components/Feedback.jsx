export default function Feedback({ message, type, detail }) {
  if (!message) return null;

  return (
    <div className={`feedback feedback-${type}`} role="alert">
      {message}
      {detail && <small className="feedback-detail">{detail}</small>}
    </div>
  );
}
