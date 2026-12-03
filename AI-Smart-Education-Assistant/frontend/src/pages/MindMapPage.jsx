import React, { useState, useCallback, useRef, useEffect, useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  Network,
  Download,
  ChevronDown,
  FolderOpen,
  Trash2,
  Pencil,
  Check,
  X,
  MessageSquare,
  HelpCircle,
  Layers,
  GraduationCap,
  Calendar,
  Minimize2,
  Maximize2,
  RotateCcw,
} from "lucide-react";
import { toast } from "sonner";
import { motion, AnimatePresence } from "framer-motion";
import {
  ReactFlow,
  MiniMap,
  Controls,
  Background,
  useNodesState,
  useEdgesState,
  addEdge,
  Panel,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import * as htmlToImage from "html-to-image";
import { documentService, aiService, noteService, mindmapService } from "@/services";
import { useSympraVoice } from "@/contexts/SympraVoiceContext";
import { useApp } from "@/contexts/AppContext";
import { ROUTES } from "@/constants";
import { generateId } from "@/utils/format";

export const MindMapPage = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { invalidateScope } = useApp();

  const [documents, setDocuments] = useState([]);
  const [savedNotes, setSavedNotes] = useState([]);
  const [savedMaps, setSavedMaps] = useState([]);
  const [sourceMode, setSourceMode] = useState("document");
  const [selectedDoc, setSelectedDoc] = useState(() => location.state?.documentId || "");
  const [selectedNoteId, setSelectedNoteId] = useState(() => location.state?.noteId || "");
  const [leftTab, setLeftTab] = useState("generator");

  const [isGenerating, setIsGenerating] = useState(false);
  const [activeMap, setActiveMap] = useState(null);
  const [rawNodes, setRawNodes, onNodesChange] = useNodesState([]);
  const [rawEdges, setRawEdges, onEdgesChange] = useEdgesState([]);
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [collapsedNodeIds, setCollapsedNodeIds] = useState([]);
  const [isRenaming, setIsRenaming] = useState(false);
  const [renameTitle, setRenameTitle] = useState("");
  const [confirmDeleteMap, setConfirmDeleteMap] = useState(null);

  const reactFlowWrapper = useRef(null);
  const reactFlowInstance = useRef(null);

  const onConnect = useCallback(
    (params) => setRawEdges((eds) => addEdge(params, eds)),
    [setRawEdges],
  );
  const [isDocumentsLoaded, setIsDocumentsLoaded] = useState(false);
  const { currentTask, completeTask, speak } = useSympraVoice();
  const taskHandledRef = useRef(null);

  useEffect(() => {
    if (location.state?.noteId) {
      setSourceMode("note");
      setSelectedNoteId(location.state.noteId);
    }
  }, [location.state]);

  const loadSavedMaps = useCallback(async () => {
    try {
      const res = await mindmapService.list({ limit: 50 });
      const items = res?.data?.items || res?.data || [];
      setSavedMaps(Array.isArray(items) ? items : []);
    } catch {
      // non-fatal
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      documentService.list().catch(() => ({ data: [] })),
      noteService.list({ limit: 50 }).catch(() => ({ data: { items: [] } })),
      loadSavedMaps(),
    ]).then(([docRes, noteRes]) => {
      if (!active) return;
      const list = Array.isArray(docRes?.data) ? docRes.data : [];
      setDocuments(
        list.map((d) => ({
          ...d,
          name: d.original_name || d.file_name || d.name,
          id: d.id || d._id,
        })),
      );
      const notes = noteRes?.data?.items || [];
      setSavedNotes(Array.isArray(notes) ? notes : []);
      setIsDocumentsLoaded(true);
    });
    return () => {
      active = false;
    };
  }, [loadSavedMaps]);

  const completedDocuments = useMemo(
    () =>
      documents.filter((d) => {
        const st = String(d.processing_status || d.status || "").toLowerCase();
        return !st || st === "completed" || st === "ready";
      }),
    [documents],
  );

  // Compute collapsed descendants & highlighted neighbor subgraph
  const { visibleNodes, visibleEdges, neighborSet } = useMemo(() => {
    const childMap = {};
    rawEdges.forEach((e) => {
      if (!childMap[e.source]) childMap[e.source] = [];
      childMap[e.source].push(e.target);
    });
    const hiddenSet = new Set();
    const walkHide = (rootId) => {
      (childMap[rootId] || []).forEach((ch) => {
        if (!hiddenSet.has(ch)) {
          hiddenSet.add(ch);
          walkHide(ch);
        }
      });
    };
    collapsedNodeIds.forEach(walkHide);

    const nSet = new Set();
    if (selectedNodeId) {
      nSet.add(selectedNodeId);
      rawEdges.forEach((e) => {
        if (e.source === selectedNodeId) nSet.add(e.target);
        if (e.target === selectedNodeId) nSet.add(e.source);
      });
    }

    const vNodes = rawNodes
      .filter((n) => !hiddenSet.has(n.id))
      .map((n) => {
        const isSelected = n.id === selectedNodeId;
        const isNeighbor = nSet.has(n.id);
        const dim = selectedNodeId && !isNeighbor;
        return {
          ...n,
          style: {
            ...(n.style || {}),
            opacity: dim ? 0.35 : 1,
            boxShadow: isSelected ? "0 0 0 3px #3b82f6" : n.style?.boxShadow,
          },
        };
      });

    const vEdges = rawEdges
      .filter((e) => !hiddenSet.has(e.source) && !hiddenSet.has(e.target))
      .map((e) => {
        const activeEdge =
          selectedNodeId &&
          (e.source === selectedNodeId || e.target === selectedNodeId);
        return {
          ...e,
          animated: Boolean(activeEdge || e.animated),
          style: {
            stroke: activeEdge ? "#2563eb" : "#94a3b8",
            strokeWidth: activeEdge ? 2.5 : 1.5,
            opacity: selectedNodeId && !activeEdge ? 0.25 : 1,
          },
        };
      });

    return { visibleNodes: vNodes, visibleEdges: vEdges, neighborSet: nSet };
  }, [rawNodes, rawEdges, collapsedNodeIds, selectedNodeId]);

  const selectedNodeObj = useMemo(
    () => rawNodes.find((n) => n.id === selectedNodeId) || null,
    [rawNodes, selectedNodeId],
  );

  const selectedNodeHasChildren = useMemo(
    () => rawEdges.some((e) => e.source === selectedNodeId),
    [rawEdges, selectedNodeId],
  );

  const handleGenerate = useCallback(
    async (overrideDocId = null) => {
      const mode = overrideDocId ? "document" : sourceMode;
      const activeDoc = overrideDocId || selectedDoc;
      if (mode === "document" && !activeDoc) {
        toast.error("Please select a completed document first");
        return;
      }
      if (mode === "note" && !selectedNoteId) {
        toast.error("Please select a saved note first");
        return;
      }

      setIsGenerating(true);
      setSelectedNodeId(null);
      setCollapsedNodeIds([]);

      try {
        const payload =
          mode === "note"
            ? { note_id: selectedNoteId, save: true, idempotency_key: `mm-${Date.now()}-${generateId()}` }
            : { document_id: activeDoc, save: true, idempotency_key: `mm-${Date.now()}-${generateId()}` };
        const response = await aiService.generateMindMap(payload);
        const data = response?.data?.mindmap || response?.data || {};
        const savedObj = response?.data?.saved_mindmap || null;

        if (Array.isArray(data.nodes) && data.nodes.length > 0 && Array.isArray(data.edges)) {
          setRawNodes(data.nodes);
          setRawEdges(data.edges);
          setActiveMap(savedObj);
          setRenameTitle(savedObj?.title || "Mind Map");
          if (savedObj) {
            setSavedMaps((prev) => [savedObj, ...prev.filter((m) => (m.id || m._id) !== (savedObj.id || savedObj._id))]);
            invalidateScope?.("mindmaps");
            invalidateScope?.("analytics");
          }
          toast.success("Mind Map generated and saved!");
          if (currentTask && currentTask.intent === "GENERATE_MINDMAP") {
            speak("Your mind map is ready.");
          }
        } else {
          throw new Error("Invalid mind map structure returned");
        }
      } catch (err) {
        toast.error(err?.response?.data?.detail || err?.message || "Failed to generate mind map");
      } finally {
        setIsGenerating(false);
        if (currentTask && currentTask.intent === "GENERATE_MINDMAP") {
          completeTask();
        }
      }
    },
    [sourceMode, selectedDoc, selectedNoteId, setRawNodes, setRawEdges, currentTask, completeTask, speak, invalidateScope],
  );

  useEffect(() => {
    if (currentTask && currentTask.intent === "GENERATE_MINDMAP" && isDocumentsLoaded) {
      if (taskHandledRef.current === currentTask.timestamp) return;
      taskHandledRef.current = currentTask.timestamp;

      let docToUse = selectedDoc;
      if (!docToUse && completedDocuments.length > 0) {
        docToUse = completedDocuments[0].id || completedDocuments[0]._id;
        setSelectedDoc(docToUse);
      }
      if (docToUse) {
        const timer = setTimeout(() => handleGenerate(docToUse), 400);
        return () => clearTimeout(timer);
      }
    }
  }, [currentTask, completedDocuments, selectedDoc, isDocumentsLoaded, handleGenerate]);

  const handleOpenSavedMap = (mm) => {
    setActiveMap(mm);
    setRenameTitle(mm.title || "Mind Map");
    setRawNodes(mm.nodes || []);
    setRawEdges(mm.edges || []);
    setSelectedNodeId(null);
    setCollapsedNodeIds([]);
  };

  const handleRenameMap = async () => {
    const id = activeMap?.id || activeMap?._id;
    if (!id || !renameTitle.trim()) {
      setIsRenaming(false);
      return;
    }
    try {
      const res = await mindmapService.update(id, { title: renameTitle.trim() });
      const updated = res?.data || res;
      setActiveMap(updated);
      setSavedMaps((prev) => prev.map((m) => ((m.id || m._id) === id ? updated : m)));
      toast.success("Mind map renamed");
    } catch {
      toast.error("Failed to rename mind map");
    } finally {
      setIsRenaming(false);
    }
  };

  const handleDeleteMap = async () => {
    if (!confirmDeleteMap) return;
    const id = confirmDeleteMap.id || confirmDeleteMap._id;
    setConfirmDeleteMap(null);
    try {
      await mindmapService.remove(id);
      setSavedMaps((prev) => prev.filter((m) => (m.id || m._id) !== id));
      if ((activeMap?.id || activeMap?._id) === id) {
        setActiveMap(null);
        setRawNodes([]);
        setRawEdges([]);
      }
      invalidateScope?.("mindmaps");
      invalidateScope?.("analytics");
      toast.success("Mind map deleted");
    } catch {
      toast.error("Failed to delete mind map");
    }
  };

  const handleExport = async (fmt) => {
    const safeName = (activeMap?.title || "MindMap").replace(/[^a-z0-9_-]+/gi, "_");
    if (fmt === "png") {
      if (!reactFlowWrapper.current) return;
      try {
        const dataUrl = await htmlToImage.toPng(reactFlowWrapper.current, {
          backgroundColor: "#ffffff",
          width: reactFlowWrapper.current.offsetWidth,
          height: reactFlowWrapper.current.offsetHeight,
          filter: (node) =>
            !(
              node instanceof HTMLElement &&
              (node.classList.contains("mindmap-export-exclude") ||
                node.classList.contains("react-flow__controls"))
            ),
        });
        const a = document.createElement("a");
        a.href = dataUrl;
        a.download = `${safeName}.png`;
        a.click();
        toast.success("Exported PNG image");
      } catch {
        toast.error("Failed to export PNG image");
      }
      return;
    }

    const mapId = activeMap?.id || activeMap?._id;
    if (!mapId) {
      toast.error("Save or generate a mind map first to export " + fmt.toUpperCase());
      return;
    }
    try {
      const blob = await mindmapService.exportFile(mapId, fmt);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${safeName}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success(`Exported ${fmt.toUpperCase()}`);
    } catch {
      toast.error(`Failed to export ${fmt.toUpperCase()}`);
    }
  };

  const toggleCollapseNode = (nid) => {
    setCollapsedNodeIds((prev) =>
      prev.includes(nid) ? prev.filter((id) => id !== nid) : [...prev, nid],
    );
  };

  const isGenerated = rawNodes.length > 0;
  const activeMapId = activeMap?.id || activeMap?._id || null;

  return (
    <div className="flex h-full flex-col overflow-hidden bg-slate-50 dark:bg-slate-900">
      <div className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-6 dark:border-slate-800 dark:bg-slate-900/50">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Network className="h-5 w-5 text-primary-500" />
            AI Mind Map Generator
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Visualize concepts, collapse branches, explore connections, and save maps
          </p>
        </div>
        <div className="flex items-center gap-2 bg-slate-100 dark:bg-slate-800 p-1 rounded-xl">
          <button
            type="button"
            onClick={() => setLeftTab("generator")}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium ${leftTab === "generator" ? "bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm" : "text-slate-500"}`}
          >
            Generator
          </button>
          <button
            type="button"
            onClick={() => {
              setLeftTab("saved");
              loadSavedMaps();
            }}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 ${leftTab === "saved" ? "bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm" : "text-slate-500"}`}
          >
            <FolderOpen className="h-3.5 w-3.5" />
            Saved ({savedMaps.length})
          </button>
        </div>
      </div>

      <div className="flex flex-1 overflow-hidden">
        <div className="w-80 border-r border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 shrink-0 flex flex-col gap-5 overflow-y-auto relative z-10 shadow-sm">
          {leftTab === "saved" ? (
            <div className="space-y-2">
              {savedMaps.length === 0 ? (
                <p className="text-xs text-slate-500 text-center py-6">
                  No saved mind maps yet. Generate one from a document or saved note.
                </p>
              ) : (
                savedMaps.map((mm) => {
                  const mid = mm.id || mm._id;
                  return (
                    <div
                      key={mid}
                      onClick={() => handleOpenSavedMap(mm)}
                      className={`rounded-xl border p-3 cursor-pointer transition ${activeMapId === mid ? "border-primary-500 bg-primary-50/70 dark:bg-primary-950/30" : "border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800"}`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-xs font-semibold text-slate-900 dark:text-slate-100 line-clamp-2">
                          {mm.title}
                        </p>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setConfirmDeleteMap(mm);
                          }}
                          className="p-1 text-slate-400 hover:text-rose-500"
                          aria-label="Delete mind map"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                        {(mm.nodes || []).length} nodes • {(mm.edges || []).length} links
                      </p>
                    </div>
                  );
                })
              )}
            </div>
          ) : (
            <>
              <div className="flex bg-slate-100 dark:bg-slate-800 p-1 rounded-xl">
                <button
                  type="button"
                  onClick={() => setSourceMode("document")}
                  className={`flex-1 py-1.5 text-xs font-medium rounded-lg ${sourceMode === "document" ? "bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm" : "text-slate-500"}`}
                >
                  From Document
                </button>
                <button
                  type="button"
                  onClick={() => setSourceMode("note")}
                  className={`flex-1 py-1.5 text-xs font-medium rounded-lg ${sourceMode === "note" ? "bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm" : "text-slate-500"}`}
                >
                  From Saved Note
                </button>
              </div>

              <div className="space-y-2">
                <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
                  {sourceMode === "document" ? "Select Completed Material" : "Select Saved Note"}
                </label>
                {sourceMode === "document" ? (
                  <>
                    <div className="relative">
                      <select
                        className="w-full appearance-none rounded-xl border border-slate-300 bg-white px-3 py-2.5 pr-9 text-sm text-slate-900 outline-none focus:border-primary-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                        value={selectedDoc}
                        onChange={(e) => setSelectedDoc(e.target.value)}
                      >
                        <option value="" disabled>
                          {completedDocuments.length === 0 ? "No completed documents" : "Choose a document..."}
                        </option>
                        {completedDocuments.map((doc) => (
                          <option key={doc._id || doc.id} value={doc._id || doc.id}>
                            {doc.original_name || doc.file_name || doc.filename || doc.name}
                          </option>
                        ))}
                      </select>
                      <ChevronDown className="absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400 pointer-events-none" />
                    </div>
                    {documents.length > completedDocuments.length && (
                      <p className="text-[11px] text-amber-600 dark:text-amber-400">
                        {documents.length - completedDocuments.length} pending/processing doc(s) hidden.
                      </p>
                    )}
                  </>
                ) : (
                  <div className="relative">
                    <select
                      className="w-full appearance-none rounded-xl border border-slate-300 bg-white px-3 py-2.5 pr-9 text-sm text-slate-900 outline-none focus:border-primary-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                      value={selectedNoteId}
                      onChange={(e) => setSelectedNoteId(e.target.value)}
                    >
                      <option value="" disabled>Choose a saved note...</option>
                      {savedNotes.map((n) => (
                        <option key={n.id || n._id} value={n.id || n._id}>
                          {n.title}
                        </option>
                      ))}
                    </select>
                    <ChevronDown className="absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400 pointer-events-none" />
                  </div>
                )}
              </div>

              <button
                type="button"
                onClick={() => handleGenerate()}
                disabled={isGenerating}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-primary-600 py-3 px-4 text-sm font-semibold text-white transition-colors hover:bg-primary-700 disabled:opacity-70 disabled:cursor-not-allowed"
              >
                {isGenerating ? (
                  <>
                    <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
                    Generating...
                  </>
                ) : (
                  <>
                    <Network className="h-4 w-4" />
                    Generate &amp; Save Map
                  </>
                )}
              </button>
            </>
          )}

          {selectedNodeObj && (
            <div className="mt-auto rounded-xl border border-primary-200 dark:border-primary-900/60 bg-primary-50/70 dark:bg-primary-950/30 p-3.5 space-y-2.5">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-primary-600 dark:text-primary-400">
                    Selected Concept ({neighborSet.size - 1} links)
                  </span>
                  <h4 className="text-sm font-bold text-slate-900 dark:text-white">
                    {selectedNodeObj.data?.label || selectedNodeObj.id}
                  </h4>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedNodeId(null)}
                  className="text-slate-400 hover:text-slate-600"
                  aria-label="Close node details"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              {selectedNodeObj.data?.description && (
                <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                  {selectedNodeObj.data.description}
                </p>
              )}
              {selectedNodeHasChildren && (
                <button
                  type="button"
                  onClick={() => toggleCollapseNode(selectedNodeObj.id)}
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200"
                >
                  {collapsedNodeIds.includes(selectedNodeObj.id) ? (
                    <><Maximize2 className="h-3.5 w-3.5" /> Expand Branch</>
                  ) : (
                    <><Minimize2 className="h-3.5 w-3.5" /> Collapse Branch</>
                  )}
                </button>
              )}
              <div className="grid grid-cols-2 gap-1.5 pt-1">
                <button
                  type="button"
                  onClick={() => navigate(ROUTES.chat, { state: { initialMessage: `Explain "${selectedNodeObj.data?.label}" in detail.` } })}
                  className="inline-flex items-center justify-center gap-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-2 py-1.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:border-primary-400"
                >
                  <MessageSquare className="h-3 w-3" /> Ask Chat
                </button>
                <button
                  type="button"
                  onClick={() => navigate(ROUTES.quiz, { state: { topic: selectedNodeObj.data?.label, documentId: activeMap?.document_id || selectedDoc } })}
                  className="inline-flex items-center justify-center gap-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-2 py-1.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:border-primary-400"
                >
                  <HelpCircle className="h-3 w-3" /> Quiz
                </button>
                <button
                  type="button"
                  onClick={() => navigate(ROUTES.flashcards, { state: { topic: selectedNodeObj.data?.label, documentId: activeMap?.document_id || selectedDoc } })}
                  className="inline-flex items-center justify-center gap-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-2 py-1.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:border-primary-400"
                >
                  <Layers className="h-3 w-3" /> Flashcards
                </button>
                <button
                  type="button"
                  onClick={() => navigate(ROUTES["ai-teacher"], { state: { topic: selectedNodeObj.data?.label, documentId: activeMap?.document_id || selectedDoc } })}
                  className="inline-flex items-center justify-center gap-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-2 py-1.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:border-primary-400"
                >
                  <GraduationCap className="h-3 w-3" /> Teacher
                </button>
                <button
                  type="button"
                  onClick={() => navigate(ROUTES.planner, { state: { revisionTitle: `Revise: ${selectedNodeObj.data?.label}` } })}
                  className="col-span-2 inline-flex items-center justify-center gap-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-2 py-1.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:border-primary-400"
                >
                  <Calendar className="h-3 w-3" /> Schedule Revision
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="flex-1 overflow-hidden bg-slate-50 dark:bg-slate-900 relative">
          <AnimatePresence mode="wait">
            {isGenerating ? (
              <motion.div
                key="generating"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="absolute inset-0 flex flex-col items-center justify-center bg-slate-50/80 dark:bg-slate-900/80 backdrop-blur-sm z-20"
              >
                <div className="h-16 w-16 animate-spin rounded-full border-4 border-slate-200 border-t-primary-500 mb-6" />
                <h3 className="text-lg font-medium text-slate-900 dark:text-white mb-2">Mapping Concepts...</h3>
                <p className="text-slate-500 dark:text-slate-400 text-sm">
                  Deduplicating nodes and computing non-overlapping hierarchy
                </p>
              </motion.div>
            ) : isGenerated ? (
              <motion.div
                key="result"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="w-full h-full relative"
                ref={reactFlowWrapper}
              >
                <ReactFlow
                  nodes={visibleNodes}
                  edges={visibleEdges}
                  onNodesChange={onNodesChange}
                  onEdgesChange={onEdgesChange}
                  onConnect={onConnect}
                  onInit={(inst) => { reactFlowInstance.current = inst; }}
                  onNodeClick={(_e, node) => setSelectedNodeId((prev) => (prev === node.id ? null : node.id))}
                  onPaneClick={() => setSelectedNodeId(null)}
                  fitView
                  className="bg-slate-50 dark:bg-slate-900"
                >
                  <Background color="#ccc" gap={16} />
                  <Controls className="bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 shadow-sm" />
                  <MiniMap
                    nodeStrokeColor={(n) => n.style?.background || "#eee"}
                    nodeColor={(n) => n.style?.background || "#fff"}
                    nodeBorderRadius={2}
                    className="mindmap-export-exclude bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 shadow-sm"
                  />
                  <Panel position="top-left" className="m-3 mindmap-export-exclude">
                    <div className="flex items-center gap-2 rounded-xl bg-white/95 dark:bg-slate-800/95 border border-slate-200 dark:border-slate-700 px-3 py-1.5 shadow-sm">
                      {isRenaming ? (
                        <>
                          <input
                            autoFocus
                            value={renameTitle}
                            onChange={(e) => setRenameTitle(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") handleRenameMap();
                              if (e.key === "Escape") setIsRenaming(false);
                            }}
                            className="text-xs font-medium bg-transparent text-slate-900 dark:text-white outline-none border-b border-primary-500"
                          />
                          <button type="button" onClick={handleRenameMap} className="text-primary-600" aria-label="Save name">
                            <Check className="h-3.5 w-3.5" />
                          </button>
                        </>
                      ) : (
                        <>
                          <span className="text-xs font-semibold text-slate-800 dark:text-slate-100 max-w-[200px] truncate">
                            {activeMap?.title || renameTitle || "Mind Map"}
                          </span>
                          {activeMapId && (
                            <button
                              type="button"
                              onClick={() => {
                                setRenameTitle(activeMap?.title || "");
                                setIsRenaming(true);
                              }}
                              className="text-slate-400 hover:text-slate-600"
                              aria-label="Rename mind map"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </Panel>
                  <Panel position="top-right" className="m-3 mindmap-export-exclude flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => reactFlowInstance.current?.fitView({ duration: 300 })}
                      className="flex items-center gap-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200 shadow-sm"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Fit
                    </button>
                    {["png", "svg", "pdf"].map((fmt) => (
                      <button
                        key={fmt}
                        type="button"
                        onClick={() => handleExport(fmt)}
                        className="flex items-center gap-1 rounded-lg bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 shadow-sm uppercase"
                      >
                        <Download className="h-3.5 w-3.5" />
                        {fmt}
                      </button>
                    ))}
                  </Panel>
                </ReactFlow>
              </motion.div>
            ) : (
              <motion.div
                key="empty"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="w-full h-full flex flex-col items-center justify-center text-center p-8"
              >
                <div className="h-24 w-24 bg-primary-50 dark:bg-primary-900/20 text-primary-500 rounded-full flex items-center justify-center mb-6">
                  <Network className="h-12 w-12" />
                </div>
                <h3 className="text-2xl font-bold text-slate-900 dark:text-white mb-3">
                  No Mind Map Generated Yet
                </h3>
                <p className="text-slate-500 dark:text-slate-400 max-w-md mx-auto text-sm">
                  Select a completed study document or saved note on the left to generate a persistent, interactive mind map. Click any node to explore connections or launch quizzes, flashcards, or AI Chat.
                </p>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      <AnimatePresence>
        {confirmDeleteMap && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4"
            onClick={() => setConfirmDeleteMap(null)}
          >
            <motion.div
              initial={{ scale: 0.96 }}
              animate={{ scale: 1 }}
              exit={{ scale: 0.96 }}
              className="w-full max-w-sm rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-5 shadow-xl"
              onClick={(e) => e.stopPropagation()}
            >
              <h3 className="text-base font-semibold text-slate-900 dark:text-white">Delete mind map?</h3>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                &ldquo;{confirmDeleteMap.title}&rdquo; will be removed permanently.
              </p>
              <div className="mt-5 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setConfirmDeleteMap(null)}
                  className="rounded-lg px-3.5 py-2 text-xs font-medium text-slate-600 dark:text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleDeleteMap}
                  className="rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-rose-700"
                >
                  Delete
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};

export default MindMapPage;
