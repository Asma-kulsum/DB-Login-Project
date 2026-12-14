import emailjs from "@emailjs/browser";

export async function sendAuthEmailNotification({
  toEmail,
  eventType,
  timestamp,
}) {
  const serviceId = import.meta.env.VITE_EMAILJS_SERVICE_ID?.trim();
  const templateId = import.meta.env.VITE_EMAILJS_TEMPLATE_ID?.trim();
  const publicKey = import.meta.env.VITE_EMAILJS_PUBLIC_KEY?.trim();

  if (!serviceId || !templateId || !publicKey) {
    return {
      sent: false,
      detail:
        "In-app notification only (add VITE_EMAILJS_* keys in frontend/.env to send real Gmail messages)",
    };
  }

  try {
    await emailjs.send(
      serviceId,
      templateId,
      { to_email: toEmail, event_type: eventType, timestamp },
      { publicKey },
    );
    return {
      sent: true,
      detail: `Confirmation email delivered to ${toEmail}`,
    };
  } catch (error) {
    console.error("EmailJS auth notification failed:", error);
    const reason = error?.text || error?.message || "Unknown provider error";
    return { sent: false, detail: `Email delivery failed: ${reason}` };
  }
}
