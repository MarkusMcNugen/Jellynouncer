 
import { useState, useEffect, useEffectEvent } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { apiService, errorMessage } from '../services/api'
import Jinja2Editor from '../components/Jinja2Editor' // Used in JSX
import { IconDuotone } from '../components/FontAwesomeIcon' // Used in JSX
import toast from 'react-hot-toast'
import logger from '../services/logger'
import { useAuthStore } from '../stores/authStore'
 

export default function Templates() {
  logger.info('[Templates] Component initialization started');
  
  const [selectedTemplate, setSelectedTemplate] = useState(null)
  // A view-only account reads the templates but cannot add, save or restore one
  const canChange = useAuthStore((state) => state.canChange)
  const [editorContent, setEditorContent] = useState('')
  const [showCheatsheet, setShowCheatsheet] = useState(false)
  const [isModified, setIsModified] = useState(false)
  const [showCreateModal, setShowCreateModal] = useState(false)
  const [newTemplateName, setNewTemplateName] = useState('')
  const [activeTab, setActiveTab] = useState('basic')
  // Word wrapping is always enabled for better template editing experience
  // Theme detection moved to editor component
  const theme = document.documentElement.classList.contains('dark') ? 'dark' : 'light'
  
  logger.debug('[Templates] State hooks initialized', {
    initialStates: {
      selectedTemplate: null,
      showCheatsheet: false,
      isModified: false,
      showCreateModal: false,
      activeTab: 'basic',
      lineWrapping: false,
      theme
    }
  })
  
  const { data: templates, refetch } = useQuery({
    queryKey: ['templates'],
    queryFn: async () => {
      const fetchTimer = logger.startTimer('[Templates] Fetch template list');
      logger.debug('[Templates] Fetching template list from API');
      
      try {
        const response = await apiService.getTemplates();
        const templates = response?.data || [];
        
        logger.info('[Templates] Template list loaded', {
          count: templates.length,
          templates: templates.map(t => ({
            name: t.name,
            isDefault: t.is_default,
            hasContent: !!t.content
          }))
        });
        
        fetchTimer.end();
        return templates;
      } catch (err) {
        logger.error('[Templates] Failed to fetch template list', {
          message: err.message,
          response: err.response?.data
        });
        throw err;
      }
    }
  })

  const saveMutation = useMutation({
    mutationFn: ({ name, content }) => {
      logger.debug('[Templates] Saving template', { 
        name, 
        contentLength: content.length,
        hasContent: !!content
      });
      return apiService.updateTemplate(name, content);
    },
    onSuccess: (_, variables) => {
      logger.info('[Templates] Template saved successfully', {
        name: variables.name,
        contentLength: variables.content.length
      });
      toast.success('Template saved.')
      setIsModified(false)
      void refetch()
    },
    onError: (err, variables) => {
      logger.error('[Templates] Failed to save template', {
        name: variables.name,
        message: err.message,
        response: err.response?.data
      });
      toast.error(`The template was not saved: ${err.response ? errorMessage(err.response.data) : err.message}`)
    }
  })

  const restoreMutation = useMutation({
    mutationFn: (name) => {
      logger.debug('[Templates] Restoring template to default', { name });
      return apiService.restoreTemplate(name);
    },
    onSuccess: (_, name) => {
      logger.info('[Templates] Template restored to default', { name });
      toast.success('The original template is back.')
      void loadTemplate(selectedTemplate)
      void refetch()
    },
    onError: (err, name) => {
      logger.error('[Templates] Failed to restore template', {
        name,
        message: err.message,
        response: err.response?.data
      });
      toast.error(`The original template was not restored: ${err.response ? errorMessage(err.response.data) : err.message}`)
    }
  })

  const createMutation = useMutation({
    mutationFn: ({ name, content }) => {
      logger.debug('[Templates] Creating new template', { 
        name,
        contentLength: content?.length || 0
      });
      return apiService.updateTemplate(name, content);
    },
    onSuccess: (_, { name }) => {
      logger.info('[Templates] Template created successfully', { name });
      toast.success('Template added.')
      setShowCreateModal(false)
      setNewTemplateName('')
      void refetch()
      void loadTemplate(name)
    },
    onError: (err, variables) => {
      logger.error('[Templates] Failed to create template', {
        name: variables.name,
        message: err.message,
        response: err.response?.data
      });
      toast.error(`The template was not added: ${err.response ? errorMessage(err.response.data) : err.message}`)
    }
  })

  const loadTemplate = async (name) => {
    const loadTimer = logger.startTimer(`[Templates] Load template: ${name}`);
    logger.debug('[Templates] Loading template content', { name });
    
    try {
      const response = await apiService.getTemplate(name)
      const content = response.data?.content || ''
      
      logger.info('[Templates] Template loaded', { 
        name, 
        contentLength: content.length,
        hasVariables: content.includes('{{')
      });
      
      setSelectedTemplate(name)
      setEditorContent(content)
      setIsModified(false)
      loadTimer.end();
    } catch (err) {
      logger.error('[Templates] Failed to load template', { 
        name, 
        message: err.message,
        response: err.response?.data
      });
      toast.error(`The template ${name} could not be opened: ${err.response ? errorMessage(err.response.data) : err.message}`)
    }
  }

  const handleEditorChange = (value) => {
    const newContent = value || ''
    logger.debug('[Templates] Editor content changed', {
      template: selectedTemplate,
      oldLength: editorContent.length,
      newLength: newContent.length,
      modified: true
    });
    setEditorContent(newContent)
    setIsModified(true)
  }

  const handleSave = () => {
    logger.debug('[Templates] Save button clicked', {
      template: selectedTemplate,
      isModified,
      contentLength: editorContent.length
    });
    
    if (isModified && selectedTemplate) {
      saveMutation.mutate({ name: selectedTemplate, content: editorContent })
    }
  }

  // Auto-select first template when templates are loaded
  useEffect(() => {
    if (templates && templates.length > 0 && !selectedTemplate) {
      const firstTemplate = templates[0].name;
      logger.debug('[Templates] Auto-selecting first template', { 
        name: firstTemplate,
        totalTemplates: templates.length
      });
      loadTemplate(firstTemplate);
    }
  }, [templates, selectedTemplate]);  
  
  // The unmount log reads the unsaved-changes flag and the selection as they are when the page closes
  const logUnmount = useEffectEvent(() => {
    logger.debug('[Templates] Component unmounting', {
      hadUnsavedChanges: isModified,
      lastSelectedTemplate: selectedTemplate
    });
  });

  useEffect(() => {
    logger.debug('[Templates] Component mounted');
    return () => logUnmount();
  }, [])

  return (
    <div className="h-full flex flex-col -mx-4 sm:-mx-6 lg:-mx-8">
      <div className="px-4 sm:px-6 lg:px-8 h-full flex flex-col">
        <div className="flex items-center justify-between py-4 border-b border-gray-200 dark:border-gray-700">
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Templates</h1>
        <div className="flex gap-2">
          <button
            onClick={() => setShowCheatsheet(!showCheatsheet)}
            className="btn btn-secondary"
          >
            <IconDuotone icon="info-circle" className="mr-2" color="text-blue-500" />
            Template guide
          </button>
        </div>
      </div>
      
      <div className="flex-1 flex">
        {/* Template List */}
        <div className="w-64 bg-white dark:bg-gray-800 border-r border-gray-200 dark:border-gray-700">
          <div className="p-4">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-gray-600 dark:text-gray-400">Templates</h3>
              <button 
                onClick={() => setShowCreateModal(true)}
                className="p-1 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-sm group disabled:opacity-40"
                title="Add a template"
                disabled={!canChange}
              >
                <IconDuotone icon="plus-circle" size="lg" className="text-gray-400 group-hover:text-purple-500 transition-colors" />
              </button>
            </div>
            
            <div className="space-y-1">
              {templates?.map(template => (
                <div
                  key={template.name}
                  onClick={() => loadTemplate(template.name)}
                  className={`
                    p-3 rounded-lg cursor-pointer transition-all duration-200
                    hover:bg-gray-100 dark:hover:bg-gray-700
                    ${selectedTemplate === template.name 
                      ? 'bg-linear-to-r from-jellyfin-purple/20 to-jellyfin-blue/20 border-l-4 border-jellyfin-purple' 
                      : ''
                    }
                  `}
                >
                  <div className="flex items-center gap-2">
                    <IconDuotone icon="file-code" className="text-gray-500 dark:text-gray-400" size="sm" />
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-sm truncate">{template.name}</p>
                      <p className="text-xs text-gray-500 dark:text-gray-400">
                        {template.is_default ? 'Built in' : 'Your own'}
                      </p>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
        
        {/* Editor Area */}
        <div className="flex-1 flex flex-col">
          {selectedTemplate ? (
            <>
              {/* Editor Header */}
              <div className="flex items-center justify-between p-4 bg-gray-50 dark:bg-gray-700 border-b border-gray-200 dark:border-gray-700">
                <div className="flex items-center gap-4">
                  <h3 className="text-lg font-semibold">{selectedTemplate}.j2</h3>
                  {isModified && (
                    <span className="text-xs text-yellow-500 flex items-center gap-1">
                      <span className="w-2 h-2 bg-yellow-500 rounded-full animate-pulse"></span>
                      Not saved
                    </span>
                  )}
                </div>
                <div className="flex gap-2">
                  <button 
                    onClick={() => { 
                      if (selectedTemplate) {
                        void restoreMutation.mutate(selectedTemplate);
                      }
                    }}
                    className="btn btn-secondary"
                    disabled={!canChange || !templates?.find(t => t.name === selectedTemplate)?.['is_default']}
                  >
                    <IconDuotone icon="undo-alt" className="mr-2" color="text-yellow-500" />
                    Restore the original
                  </button>
                  <button 
                    onClick={() => { saveMutation.mutate({ name: selectedTemplate, content: editorContent }) }}
                    className="btn btn-primary"
                    disabled={!isModified || !canChange}
                  >
                    <IconDuotone icon="save" className="mr-2" color="text-green-500" />
                    Save
                  </button>
                </div>
              </div>
              
              {/* CodeMirror 6 Jinja2 Editor */}
              <div className="flex-1 relative overflow-hidden" style={{ minWidth: 0 }}>
                <Jinja2Editor
                  value={editorContent}
                  onChange={handleEditorChange}
                  onSave={handleSave}
                  theme={theme}
                  height="calc(100vh - 200px)"
                  readOnly={!canChange}
                  placeholder="Write the template here"
                  lineWrapping={true}
                />
                
                {/* Jinja2 Cheatsheet Overlay */}
                {showCheatsheet && (
                  <div className="absolute top-4 right-4 w-[600px] max-h-[90vh] card overflow-auto z-50">
                    <div className="flex items-center justify-between mb-4">
                      <h4 className="font-semibold text-lg">Template guide</h4>
                      <button 
                        onClick={() => setShowCheatsheet(false)}
                        className="p-1 hover:bg-gray-100 dark:hover:bg-gray-700 rounded-sm"
                      >
                        <IconDuotone icon="xmark" size="lg" />
                      </button>
                    </div>
                    
                    <div className="space-y-4">
                      {/* Variables */}
                      <div>
                        <h5 className="text-sm font-semibold text-jellyfin-purple mb-2">Variables</h5>
                        <div className="space-y-1">
                          <CodeExample 
                            code="{{ item.name }}"
                            description="Show a value"
                          />
                          <CodeExample 
                            code="{{ item.name | default('Unknown') }}"
                            description="Show a value, or this text when it is empty"
                          />
                          <CodeExample 
                            code="{{ item.name | truncate(50) }}"
                            description="Shorten to 50 characters"
                          />
                        </div>
                      </div>
                      
                      {/* Control Structures */}
                      <div>
                        <h5 className="text-sm font-semibold text-jellyfin-purple mb-2">Conditions and loops</h5>
                        <div className="space-y-1">
                          <CodeExample 
                            code="{% if item.resolution == '4K' %}\n  4K content\n{% endif %}"
                            description="Show text only when a condition holds"
                          />
                          <CodeExample 
                            code="{% for genre in item.genres %}\n  {{ genre }}\n{% endfor %}"
                            description="Repeat for each genre"
                          />
                          <CodeExample 
                            code="{% set quality = item.resolution or 'Unknown' %}"
                            description="Keep a value to use again"
                          />
                        </div>
                      </div>
                      
                      {/* Filters */}
                      <div>
                        <h5 className="text-sm font-semibold text-jellyfin-purple mb-2">Common filters</h5>
                        <div className="space-y-1">
                          <CodeExample 
                            code="{{ item.name | upper }}"
                            description="In capital letters"
                          />
                          <CodeExample 
                            code="{{ item.overview | truncate(200, True, '...') }}"
                            description="Shorten to 200 characters, ending in ..."
                          />
                          <CodeExample 
                            code="{{ item.genres | join(', ') }}"
                            description="List the genres with commas"
                          />
                          <CodeExample 
                            code="{{ item.name | tojson }}"
                            description="Write a value safely into the message; use it for every value"
                          />
                        </div>
                      </div>
                      
                      {/* Available Variables with Tabs */}
                      <div>
                        <h5 className="text-sm font-semibold text-jellyfin-purple mb-2">What a template can use</h5>
                        
                        {/* Tab Navigation */}
                        <div className="flex flex-wrap gap-1 mb-2 border-b border-gray-200 dark:border-gray-700">
                          {['basic', 'video', 'audio', 'tv', 'metadata', 'server'].map(tab => (
                            <button
                              key={tab}
                              onClick={() => setActiveTab(tab)}
                              className={`px-3 py-1 text-xs font-medium capitalize transition-colors ${
                                activeTab === tab 
                                  ? 'text-jellyfin-purple border-b-2 border-jellyfin-purple' 
                                  : 'text-gray-500 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white'
                              }`}
                            >
                              {tab}
                            </button>
                          ))}
                        </div>
                        
                        {/* Tab Content */}
                        <div className="text-xs space-y-1 text-gray-600 dark:text-gray-400 max-h-[300px] overflow-y-auto">
                          {activeTab === 'basic' && (
                            <>
                              <div><span className="text-blue-700 dark:text-blue-400">item.item_id</span> - Unique Jellyfin ID</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.name</span> - Media title</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.item_type</span> - Movie/Episode/Series/Audio</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.year</span> - Release year</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.overview</span> - Description/plot</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.tagline</span> - Marketing tagline</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.official_rating</span> - MPAA/TV rating</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.genres</span> - List of genres</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.studios</span> - Production studios, or a book&apos;s publisher</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.tags</span> - User tags</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.runtime_formatted</span> - Duration (e.g., &quot;2h 15m&quot;)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.premiere_date</span> - Original release date</div>
                            </>
                          )}
                          
                          {activeTab === 'video' && (
                            <>
                              <div><span className="text-blue-700 dark:text-blue-400">item.resolution</span> - Resolution as Jellyfin names it (1080p, 4K)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_height</span> - Height in pixels (1080, 800)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_width</span> - Width in pixels (1920, 3840)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_codec</span> - Codec (h264, hevc, av1)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_profile</span> - Profile (High, Main10)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_range</span> - SDR/HDR10/DolbyVision</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_framerate</span> - FPS (24, 60)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.aspect_ratio</span> - Aspect ratio (16:9)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_bitrate</span> - Bitrate in bps</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_bitdepth</span> - Bit depth (8, 10)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_colorspace</span> - Color space</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_interlaced</span> - True if interlaced</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.video_language</span> - Language code</div>
                            </>
                          )}
                          
                          {activeTab === 'audio' && (
                            <>
                              <div><span className="text-blue-700 dark:text-blue-400">item.audio_codec</span> - Codec (aac, ac3, dts)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.audio_channels</span> - Channels (2, 6, 8)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.audio_language</span> - Language code</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.audio_bitrate</span> - Bitrate in bps</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.audio_samplerate</span> - Sample rate (48000)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.audio_title</span> - Track title</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.audio_default</span> - Default track</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.subtitle_language</span> - Subtitle language</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.subtitle_codec</span> - Subtitle format</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.subtitle_forced</span> - Forced subtitle</div>
                            </>
                          )}
                          
                          {activeTab === 'tv' && (
                            <>
                              <div><span className="text-blue-700 dark:text-blue-400">item.series_name</span> - TV series name</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.series_id</span> - Series ID</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.season_number</span> - Season number</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.season_id</span> - Season ID</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.episode_number</span> - Episode number</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.season_number_padded</span> - Padded (01, 02)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.episode_number_padded</span> - Padded (01, 02)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.air_time</span> - Air time</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.series_premiere_date</span> - Series premiere</div>
                            </>
                          )}
                          
                          {activeTab === 'metadata' && (
                            <>
                              <div><span className="text-blue-700 dark:text-blue-400">item.imdb_id</span> - IMDb ID (tt1234567)</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.tmdb_id</span> - TMDB ID</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.tvdb_id</span> - TVDB ID</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.tvdb_slug</span> - TVDB URL slug</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.file_path</span> - File system path</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.file_size</span> - File size in bytes</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.library_name</span> - Jellyfin library</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.date_created</span> - Added to Jellyfin</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.date_modified</span> - Last modified</div>
                            </>
                          )}
                          
                          {activeTab === 'server' && (
                            <>
                              <div><span className="text-blue-700 dark:text-blue-400">item.server_id</span> - Server ID</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.server_name</span> - Server name</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.server_version</span> - Server version</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.server_url</span> - Server URL</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.notification_type</span> - Event type</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.timestamp</span> - Local timestamp</div>
                              <div><span className="text-blue-700 dark:text-blue-400">item.utc_timestamp</span> - UTC timestamp</div>
                            </>
                          )}
                        </div>
                      </div>
                      
                      {/* Best Practices */}
                      <div>
                        <h5 className="text-sm font-semibold text-jellyfin-purple mb-2">Good habits</h5>
                        <ul className="text-xs space-y-1 text-gray-600 dark:text-gray-400">
                          <li>• Pass every value through <code className="text-green-700 dark:text-green-400">| tojson</code>, so quotes and line breaks in a title cannot break the message.</li>
                          <li>• Try a template with titles that hold quotes or accented letters.</li>
                          <li>• Use <code className="text-green-700 dark:text-green-400">default()</code> for fields an item may not have.</li>
                          <li>• Stay within Discord&apos;s limits: 256 characters for a title, 4,096 for a description.</li>
                          <li>• Use <code className="text-green-700 dark:text-green-400">truncate()</code> to shorten long text.</li>
                        </ul>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="flex-1 flex items-center justify-center">
              <div className="text-center">
                <IconDuotone icon="file-code" size="3x" className="text-gray-500 dark:text-gray-400 mx-auto mb-4" />
                <p className="text-gray-600 dark:text-gray-400">Choose a template on the left to edit it.</p>
              </div>
            </div>
          )}
        </div>
      </div>
      {/* Add Template Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-gray-800 rounded-lg p-6 max-w-md w-full mx-4">
            <h2 className="text-xl font-bold text-gray-900 dark:text-white mb-4">
              Add a template
            </h2>

            <div className="mb-4">
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2" htmlFor="new-template-name">
                Name
              </label>
              <input
                id="new-template-name"
                type="text"
                value={newTemplateName}
                onChange={(e) => setNewTemplateName(e.target.value)}
                placeholder="For example: compact_movie"
                className="w-full rounded-md border-gray-300 bg-white text-gray-900 focus:border-purple-500 focus:ring-purple-500 dark:border-gray-600 dark:bg-gray-700 dark:text-white"
                autoFocus
              />
              <p className={`mt-1 text-xs ${newTemplateName.trim() && !validTemplateName(newTemplateName)
                ? 'text-red-700 dark:text-red-400' : 'text-gray-500 dark:text-gray-400'}`}>
                Letters, digits, - and _ only. The new template starts as a copy of the one open now.
              </p>
            </div>

            <div className="flex gap-3">
              <button
                onClick={() => {
                  createMutation.mutate({
                    name: templateNameOf(newTemplateName),
                    content: selectedTemplate ? editorContent : STARTING_TEMPLATE,
                  });
                }}
                disabled={!validTemplateName(newTemplateName) || createMutation.isPending}
                className="flex-1 bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white font-medium py-2 px-4 rounded-sm transition-colors"
              >
                {createMutation.isPending ? 'Adding' : 'Add'}
              </button>
              <button
                onClick={() => {
                  setShowCreateModal(false);
                  setNewTemplateName('');
                }}
                className="flex-1 bg-gray-100 hover:bg-gray-200 text-gray-700 dark:bg-gray-700 dark:hover:bg-gray-600 dark:text-gray-300 font-medium py-2 px-4 rounded-sm transition-colors"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
      </div>
    </div>
  )
}

// A template's name as the server takes it: without the .j2 the file name ends in
const templateNameOf = (name) => name.trim().replace(/\.j2$/i, '')

// Template names may hold letters, digits, - and _ only
const validTemplateName = (name) => /^[A-Za-z0-9_-]+$/.test(templateNameOf(name))

// What a new template holds when no template is open: one Discord embed with the item's name and overview
const STARTING_TEMPLATE = `{
  "embeds": [
    {
      "title": {{ item.name | tojson }},
      "description": {{ (item.overview or '') | truncate(300, True, '...') | tojson }},
      "color": {{ color }}
    }
  ]
}
`

// Helper component for code examples
const CodeExample = ({ code, description }) => (
  <div className="bg-gray-50 dark:bg-gray-700 p-2 rounded-sm">
    <pre className="text-xs font-mono text-green-700 dark:text-green-400 mb-1 whitespace-pre-wrap">{code}</pre>
    <p className="text-xs text-gray-500 dark:text-gray-400">{description}</p>
  </div>
)