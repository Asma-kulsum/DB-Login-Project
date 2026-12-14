export default function Feedback({ message, type }) {
  if (!message) return null;

  return (
    <div className={`feedback feedback-${type}`} role="alert">
      {message}
    </div>
  );
}
