const menuToggle = document.querySelector(".menu-toggle");
const navLinks = document.querySelector(".nav-links");

menuToggle?.addEventListener("click", () => {
  const open = menuToggle.getAttribute("aria-expanded") === "true";
  menuToggle.setAttribute("aria-expanded", String(!open));
  navLinks.classList.toggle("open", !open);
});

document.querySelectorAll(".nav-links a").forEach((link) => {
  link.addEventListener("click", () => {
    navLinks.classList.remove("open");
    menuToggle?.setAttribute("aria-expanded", "false");
  });
});

const dateInput = document.querySelector('input[name="preferred_date"]');
if (dateInput) dateInput.min = new Date().toISOString().split("T")[0];

const bookingForm = document.querySelector("#booking-form");
bookingForm?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const status = bookingForm.querySelector(".form-status");
  const submit = bookingForm.querySelector(".form-submit");
  submit.disabled = true;
  status.textContent = "Submitting...";

  const data = Object.fromEntries(new FormData(bookingForm).entries());
  data.consent = bookingForm.elements.consent.checked;

  try {
    const response = await fetch("/api/appointments", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Unable to submit your request.");
    bookingForm.reset();
    status.innerHTML = `<strong>Request received</strong><br>Reference: ${result.reference}. Status: Pending. The clinic must confirm availability.`;
  } catch (error) {
    status.textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});

const chatWindow = document.querySelector(".chat-window");
const chatMessages = document.querySelector("#chat-messages");
const chatForm = document.querySelector("#chat-form");

function setChat(open) {
  chatWindow?.classList.toggle("open", open);
  chatWindow?.setAttribute("aria-hidden", String(!open));
  if (open) chatForm?.querySelector("input")?.focus();
}

document.querySelectorAll("[data-open-chat]").forEach((button) => button.addEventListener("click", () => setChat(true)));
document.querySelector("[data-close-chat]")?.addEventListener("click", () => setChat(false));

function appendMessage(text, role) {
  if (!chatMessages) return;
  const bubble = document.createElement("div");
  bubble.className = role === "user" ? "user-message" : "bot-message";
  bubble.textContent = text;
  chatMessages.appendChild(bubble);
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

async function sendChatMessage(message) {
  if (!message.trim()) return;
  appendMessage(message, "user");
  const typing = document.createElement("div");
  typing.className = "bot-message typing";
  typing.textContent = "•••";
  chatMessages.appendChild(typing);
  chatMessages.scrollTop = chatMessages.scrollHeight;

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({message}),
    });
    const result = await response.json();
    typing.remove();
    appendMessage(response.ok ? result.reply : result.error, "bot");
  } catch {
    typing.remove();
    appendMessage("I am unable to respond right now. Please call or WhatsApp the clinic.", "bot");
  }
}

chatForm?.addEventListener("submit", (event) => {
  event.preventDefault();
  const input = chatForm.elements.message;
  sendChatMessage(input.value);
  input.value = "";
});

document.querySelectorAll("[data-chat-message]").forEach((button) => {
  button.addEventListener("click", () => sendChatMessage(button.dataset.chatMessage));
});
