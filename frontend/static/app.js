// Small helper shared by every dashboard page: JSON requests with the CSRF token and uniform errors.
async function api(method, url, body) {
  const token = document.querySelector('meta[name="csrf-token"]')?.content || '';
  const res = await fetch(url, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': token },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) { window.location = '/login'; throw new Error('Signed out'); }
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.error?.message || 'Something went wrong. Please try again.');
  return data;
}
function money(amount, currency) {
  return currency + ' ' + Number(amount || 0).toLocaleString('en-US', { maximumFractionDigits: 2 });
}
function when(iso) { return new Date(iso).toLocaleString(); }
