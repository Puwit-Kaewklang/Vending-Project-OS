/* =========================================================
   ChillSip — หลังบ้าน: หน้าเข้าสู่ระบบ
     POST /api/admin/login  body: { username, password }
          200 { username } · 401 ชื่อหรือรหัสผิด · 429 ผิดหลายครั้ง รอ 5 นาที
   ========================================================= */

const form = document.getElementById("loginForm");
const errorText = document.getElementById("loginError");
const submit = document.getElementById("loginSubmit");

// กลับไปหน้าที่ตั้งใจจะเปิด (รับเฉพาะหน้าในหลังบ้าน กันลิงก์พาไปเว็บอื่น)
function nextPage() {
  const next = new URLSearchParams(location.search).get("next") || "";
  return next.startsWith("/admin/") && !next.startsWith("//") && !next.includes("\\") ? next : "./";
}

const MESSAGES = {
  401: "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง",
  429: "ลองผิดหลายครั้งเกินไป กรุณารอ 5 นาทีแล้วลองใหม่",
};

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = form.elements.username.value.trim();
  const password = form.elements.password.value;
  if (!username || !password) {
    errorText.textContent = "กรอกชื่อผู้ใช้และรหัสผ่าน";
    return;
  }
  submit.disabled = true;
  errorText.textContent = "";
  try {
    const res = await fetch("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (res.ok) {
      location.replace(nextPage());
      return;
    }
    errorText.textContent = MESSAGES[res.status] || "เข้าสู่ระบบไม่สำเร็จ กรุณาลองใหม่";
    form.elements.password.value = "";
    form.elements.password.focus();
  } catch {
    errorText.textContent = "เชื่อมต่อ server ไม่ได้ กรุณาลองใหม่";
  } finally {
    submit.disabled = false;
  }
});

// ล็อกอินอยู่แล้ว (เช่นกดย้อนกลับมา) → ไปหน้าหลังบ้านเลย
fetch("/api/admin/me", { cache: "no-store" }).then((res) => {
  if (res.ok) location.replace(nextPage());
}).catch(() => {});
