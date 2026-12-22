let csrf = null;
export const setCsrf = (t) => { csrf = t; };

export async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(csrf ? { "X-CSRF-Token": csrf } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(typeof data.detail === "string" ? data.detail : "Something went wrong.");
    err.status = res.status;
    throw err;
  }
  return data;
}

export const HOME = { developer: "/developer", admin: "/admin", photographer: "/photographer" };

/** Multipart upload with progress (fetch cannot report upload progress). */
export function uploadFiles(path, files, onProgress) {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/${path}`);
    xhr.withCredentials = true;
    if (csrf) xhr.setRequestHeader("X-CSRF-Token", csrf);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let d = {};
      try { d = JSON.parse(xhr.responseText); } catch {}
      if (xhr.status < 300) resolve(d);
      else {
        const err = new Error(typeof d.detail === "string" ? d.detail : "Upload failed.");
        err.status = xhr.status;
        reject(err);
      }
    };
    xhr.onerror = () => reject(new Error("Network error. Check your connection and try again."));
    xhr.send(fd);
  });
}

/** Upload a single image file (cover image, studio logo) with CSRF header. */
export async function uploadFile(path, file, field = "file") {
  const fd = new FormData();
  fd.append(field, file);
  const res = await fetch(`/api${path}`, {
    method: "POST",
    credentials: "same-origin",
    headers: csrf ? { "X-CSRF-Token": csrf } : {},
    body: fd,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(typeof data.detail === "string" ? data.detail : "Upload failed.");
    err.status = res.status;
    throw err;
  }
  return data;
}
