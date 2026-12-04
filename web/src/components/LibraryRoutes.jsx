import { useEffect, useState } from 'react';
import api, { errorMessage } from '../services/api';
import { Notice, Section, SelectField } from './ConfigFields';
import { configDescriptions as help } from '../utils/configDescriptions';
import { ROUTE_OPTIONS, routeNote } from '../utils/libraryRoutes';

// The Libraries section of the Discord settings: one setting per Jellyfin library, read from Jellyfin when the
// section opens, plus one for each route whose library Jellyfin no longer has, so it can be cleared
const LibraryRoutes = ({ routes = {}, webhooks = {}, onChange }) => {
  const [libraries, setLibraries] = useState(null);
  const [failure, setFailure] = useState(null);

  useEffect(() => {
    let current = true;
    api.get('/api/jellyfin/libraries', { quiet: true })
      .then(({ data }) => current && setLibraries(data.libraries || []))
      .catch((err) => current && setFailure(err.response ? errorMessage(err.response.data) : err.message));
    return () => {
      current = false;
    };
  }, []);

  const setRoute = (id, route) => {
    const next = { ...routes };
    if (route) {
      next[id] = route;
    } else {
      delete next[id];
    }
    onChange(next);
  };

  const listed = new Set((libraries || []).map((library) => library.id));
  const gone = libraries ? Object.keys(routes).filter((id) => !listed.has(id)) : [];

  return (
    <Section title="Libraries"
      description="Where each library's items are announced. The list comes from Jellyfin, so a new or renamed library shows up here.">
      {failure && (
        <Notice tone="warning">{failure}. Settings already made here keep working.</Notice>
      )}
      {!failure && libraries === null && <Notice>Reading the libraries from Jellyfin...</Notice>}
      {libraries?.length === 0 && gone.length === 0 && <Notice>Jellyfin has no libraries.</Notice>}
      {(libraries?.length > 0 || gone.length > 0) && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {libraries.map((library) => {
            const note = routeNote(routes[library.id] || '', library.kind, webhooks);
            return (
              <div key={library.id}>
                <SelectField label={library.name} tooltip={help.discord.library_routes}
                  value={routes[library.id] || ''} options={ROUTE_OPTIONS}
                  onChange={(value) => setRoute(library.id, value)} />
                {note && (
                  <p className={`mt-1 text-xs ${note.warning ? 'text-amber-700 dark:text-amber-400' : 'text-gray-500 dark:text-gray-400'}`}>
                    {note.text}
                  </p>
                )}
              </div>
            );
          })}
          {gone.map((id) => (
            <div key={id}>
              <SelectField label="A library Jellyfin no longer has" tooltip={help.discord.library_routes}
                value={routes[id]} options={ROUTE_OPTIONS} onChange={(value) => setRoute(id, value)} />
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                Choose By each item&apos;s kind to remove this setting.
              </p>
            </div>
          ))}
        </div>
      )}
    </Section>
  );
};

export default LibraryRoutes;
