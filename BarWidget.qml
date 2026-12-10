import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "io.github.0xbinayak.power-control"
  implicitWidth: launcher.implicitWidth
  implicitHeight: launcher.implicitHeight

  property bool popupOpen: false
  property var snapshot: ({})
  property string feedback: ""
  readonly property string helper: decodeURIComponent(String(Qt.resolvedUrl("power-control.py")).replace(/^file:\/\//, ""))

  function close() { popupOpen = false }

  function refresh() {
    if (popupOpen && !statusProcess.running && !applyProcess.running)
      statusProcess.running = true
  }

  function apply(kind, value) {
    if (applyProcess.running)
      return
    feedback = ""
    applyProcess.command = ["python3", helper, "set", kind, value, "--reason", catalog.t("authorizationReason")]
    applyProcess.running = true
  }

  onPopupOpenChanged: {
    if (popupOpen)
      refresh()
  }

  Translations {
    id: catalog
    directory: Qt.resolvedUrl("i18n")
  }

  Timer {
    interval: 2000
    repeat: true
    running: root.popupOpen
    onTriggered: root.refresh()
  }

  Process {
    id: statusProcess
    command: ["python3", root.helper, "status"]
    stdout: StdioCollector { id: statusOutput }
    onExited: function(code) {
      if (code === 0) {
        try {
          root.snapshot = JSON.parse(statusOutput.text)
          if (root.feedback === "statusError")
            root.feedback = ""
          return
        } catch (error) {
          console.warn("Power Control received an invalid CPU snapshot")
        }
      }
      root.snapshot = ({})
      if (root.feedback === "")
        root.feedback = "statusError"
    }
  }

  Process {
    id: applyProcess
    stdout: StdioCollector { id: applyOutput }
    onExited: function(code) {
      if (code !== 0) {
        let key = "applyError"
        try {
          const error = JSON.parse(applyOutput.text).error
          if (["invalidChoice", "notInstalled", "daemonInactive", "authorizationUnavailable",
               "unsupported", "authorizationCancelled", "commandFailed", "notApplied", "busy",
               "conflictingServices", "runtimeUnavailable"].includes(error))
            key = error
        } catch (error) {
          console.warn("Power Control could not read the override result")
        }
        root.feedback = key
      }
      root.refresh()
    }
  }

  WidgetButton {
    id: launcher
    anchors.fill: parent
    bar: root.bar
    text: "󰠠"
    tooltipText: catalog.t("title")
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.LeftButton)
        root.popupOpen = !root.popupOpen
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(526))
    contentHeight: popup.fittedContentHeight(content.implicitHeight)

    Flickable {
      anchors.fill: parent
      contentWidth: width
      contentHeight: content.implicitHeight
      clip: true
      interactive: contentHeight > height
      boundsBehavior: Flickable.StopAtBounds

      PowerPanel {
        id: content
        width: parent.width
        dataSnapshot: root.snapshot
        strings: catalog
        busy: applyProcess.running
        feedback: root.feedback
        onApply: function(kind, value) { root.apply(kind, value) }
        onOpenApp: {
          root.close()
          Quickshell.execDetached(["gtk-launch", "auto-cpufreq-gtk"])
        }
      }
    }
  }
}
