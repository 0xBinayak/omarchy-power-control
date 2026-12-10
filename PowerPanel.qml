import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

ColumnLayout {
  id: panel
  required property var dataSnapshot
  required property var strings
  required property bool busy
  required property string feedback
  signal apply(string kind, string value)

  spacing: Style.space(9)

  readonly property bool controlsReady: dataSnapshot.daemonActive === true
      && dataSnapshot.canAuthorize === true
      && (dataSnapshot.conflictingServices || []).length === 0 && !busy

  function describe(value) {
    if (value === null || value === undefined || value === "")
      return strings.t("unavailableValue")
    return value === "mixed" ? strings.t("mixed") : String(value)
  }

  function number(value, decimals) {
    return typeof value === "number" ? Commons.I18n.formatNumber(value, decimals) : strings.t("unavailableValue")
  }

  function unit(key, value, decimals) {
    return typeof value === "number" ? strings.t(key).arg(number(value, decimals)) : strings.t("unavailableValue")
  }

  component Label: Text {
    textFormat: Text.PlainText
    color: Commons.Color.popups.text
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    verticalAlignment: Text.AlignVCenter
  }

  component Heading: Label {
    font.bold: true
    Layout.fillWidth: true
  }

  component Choices: RowLayout {
    id: choices
    required property string kind
    required property var options
    required property string current
    required property var supported
    Layout.fillWidth: true
    spacing: Style.space(6)

    Repeater {
      model: choices.options
      delegate: Button {
        required property var modelData
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.minimumWidth: 0
        text: panel.strings.t(modelData.value)
        iconText: modelData.icon || ""
        selected: choices.current === modelData.value
        enabled: panel.controlsReady && choices.supported.includes(modelData.value)
        foreground: Commons.Color.popups.text
        focusable: true
        bordered: true
        onClicked: panel.apply(choices.kind, modelData.value)
      }
    }
  }

  component Readings: GridLayout {
    id: readings
    required property var rows
    Layout.fillWidth: true
    columns: 2
    columnSpacing: Style.space(14)
    rowSpacing: Style.space(4)

    Repeater {
      model: readings.rows.length * 2
      delegate: Label {
        required property int index
        readonly property int rowIndex: Math.floor(index / 2)
        readonly property bool isValue: index % 2 === 1
        Layout.fillWidth: true
        Layout.preferredWidth: isValue ? 42 : 58
        Layout.minimumWidth: 0
        wrapMode: Text.Wrap
        text: isValue ? readings.rows[rowIndex][1] : panel.strings.t(readings.rows[rowIndex][0])
        font.bold: isValue
      }
    }
  }

  Heading {
    text: panel.strings.t("title")
    font.pixelSize: Style.font.subtitle
  }

  Heading { text: panel.strings.t("profiles") }
  Choices {
    kind: "profile"
    options: [{value: "power-saver", icon: "󰌪"}, {value: "balanced", icon: "󰾅"}, {value: "performance", icon: "󰓅"}]
    current: panel.dataSnapshot.profile || ""
    supported: (panel.dataSnapshot.governorChoices || []).map(choice => ({
      reset: "balanced", powersave: "power-saver", performance: "performance"
    })[choice])
  }

  Heading { text: panel.strings.t("governorOverride") }
  Choices {
    kind: "governor"
    options: [{value: "reset"}, {value: "powersave"}, {value: "performance"}]
    current: panel.dataSnapshot.governorOverride === "default" ? "reset" : panel.dataSnapshot.governorOverride || ""
    supported: panel.dataSnapshot.governorChoices || []
  }

  Heading { text: panel.strings.t("turboOverride") }
  Choices {
    kind: "turbo"
    options: [{value: "auto"}, {value: "never"}, {value: "always"}]
    current: panel.dataSnapshot.turboOverride || ""
    supported: panel.dataSnapshot.turboSupported === true ? ["auto", "never", "always"] : []
  }

  Label {
    Layout.fillWidth: true
    wrapMode: Text.Wrap
    visible: text !== ""
    text: {
      if (panel.busy) return panel.strings.t("applying")
      if (panel.feedback) return panel.strings.t(panel.feedback)
      if (panel.dataSnapshot.installed === undefined) return panel.strings.t("loading")
      if (!panel.dataSnapshot.installed) return panel.strings.t("install")
      if (!panel.dataSnapshot.daemonActive) return panel.strings.t("inactive")
      if ((panel.dataSnapshot.conflictingServices || []).length > 0)
        return panel.strings.t("conflictDetails").arg(panel.dataSnapshot.conflictingServices.join(", "))
      if (!panel.dataSnapshot.canAuthorize) return panel.strings.t("noAuth")
      return ""
    }
  }

  Heading {
    Layout.topMargin: Style.space(4)
    text: panel.strings.t("state")
  }
  Readings {
    rows: [
      ["governor", panel.describe(panel.dataSnapshot.governor)],
      ["epp", panel.describe(panel.dataSnapshot.epp)],
      ["epb", panel.describe(panel.dataSnapshot.epb)],
      ["boost", typeof panel.dataSnapshot.turboEnabled === "boolean"
        ? panel.strings.t(panel.dataSnapshot.turboEnabled ? "on" : "off")
        : panel.describe(panel.dataSnapshot.turboEnabled)]
    ]
  }

  Heading {
    Layout.topMargin: Style.space(4)
    text: panel.strings.t("stats")
  }
  Readings {
    rows: [
      ["usage", panel.unit("percent", panel.dataSnapshot.cpuUsage, 1)],
      ["load", panel.number(panel.dataSnapshot.load1, 2)],
      ["loadAverage", typeof panel.dataSnapshot.load15 === "number"
        ? [panel.dataSnapshot.load1, panel.dataSnapshot.load5, panel.dataSnapshot.load15]
            .map(value => panel.number(value, 2)).join(" / ")
        : panel.strings.t("unavailableValue")],
      ["temperature", panel.unit("degrees", panel.dataSnapshot.cpuTemperature, 1)],
      ["minimum", panel.unit("speed", typeof panel.dataSnapshot.minCoreMhz === "number"
        ? panel.dataSnapshot.minCoreMhz / 1000 : null, 2)],
      ["peak", panel.unit("speed", typeof panel.dataSnapshot.peakCoreMhz === "number"
        ? panel.dataSnapshot.peakCoreMhz / 1000 : null, 2)]
    ]
  }
}
