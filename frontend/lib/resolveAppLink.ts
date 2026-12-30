const UUID =
  '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}';

function matchPath(link: string, pattern: RegExp): string | null {
  const match = link.match(pattern);
  return match?.[1] ?? null;
}

/**
 * Map stored notification links onto routes that exist in the static export.
 * Deep `/entity/<uuid>` paths 404 or render the home page on Render.
 */
export function resolveAppLink(link: string | null | undefined): string {
  if (!link) return '/';
  const path = link.trim();

  const taskId = matchPath(path, new RegExp(`^/tasks/(${UUID})/?$`));
  if (taskId) return `/tasks/?id=${encodeURIComponent(taskId)}`;

  const projectId = matchPath(path, new RegExp(`^/projects/(${UUID})/?$`));
  if (projectId) return `/projects/?id=${encodeURIComponent(projectId)}`;

  const companyId = matchPath(path, new RegExp(`^/compan(?:y|ies)/(${UUID})/?$`));
  if (companyId) return `/companies/detail/?id=${encodeURIComponent(companyId)}`;

  const carId = matchPath(path, new RegExp(`^/cars/(${UUID})/?$`));
  if (carId) return `/cars/detail/?id=${encodeURIComponent(carId)}`;

  const eventId = matchPath(path, new RegExp(`^/events/(${UUID})/?$`));
  if (eventId) return `/events/detail/?id=${encodeURIComponent(eventId)}`;

  const approvalId = matchPath(path, new RegExp(`^/approvals/(${UUID})/?$`));
  if (approvalId) return `/approvals/?id=${encodeURIComponent(approvalId)}`;

  const meetingId = matchPath(path, new RegExp(`^/calendar/(${UUID})/?$`));
  if (meetingId) return `/calendar/?meeting_id=${encodeURIComponent(meetingId)}`;

  if (new RegExp(`^/daily-calls/${UUID}/?$`).test(path)) return '/contacts/';

  return path;
}
