/* Split Nodes: Sensor Tuning-style RSSI graphs for each split node, under its split's status row.
   Uses the Settings page's own nodeModel (SmoothieChart) and CSS, fed by the plugin's 'split_nodes_rssi' message. */
$(document).ready(function () {
	var cards = {};  // 'slot-index' -> {model, el}
	var slotPorts = {};  // slot -> port its cards were built for

	function escapeText(text) {
		return $('<div>').text(String(text)).html();
	}

	function statusRow(slot) {
		return $('#genericOption_status' + slot).closest('li');
	}

	function removeSlot(slot) {
		$('li.split-nodes-graphs[data-slot="' + slot + '"]').remove();
		for (var key in cards) {
			if (key.indexOf(slot + '-') === 0) {
				cards[key].model.graph.stop();
				delete cards[key];
			}
		}
	}

	function slotList(slot) {
		var row = $('li.split-nodes-graphs[data-slot="' + slot + '"]');
		if (!row.length) {
			removeSlot(slot);  // panel was rebuilt; drop charts bound to the old canvases
			var status = statusRow(slot);
			if (!status.length) {
				return null;  // panel not on the page
			}
			row = $('<li class="split-nodes-graphs">').attr('data-slot', slot)
				.append('<div class="node-list">');
			status.after(row);
		}
		return row.find('.node-list');
	}

	function makeCard(list, slot, node) {
		var el = $('<div class="node">');
		el.append($('<h3>').text(__('Split') + ' ' + slot + ' · ' + __('Seat') + ' ' + node.seat));
		el.append('<div class="channel-block"><span class="fr"></span></div>');
		var canvas = $('<canvas>');
		el.append($('<div class="rssi-graph">').append(canvas));
		el.append($('<div class="crossing">').text(__('Clear')));
		var rows = [['RSSI', 'rssi'], ['EnterAt', 'enter_at'], ['ExitAt', 'exit_at'], ['NodePeak', 'node_peak'],
			['NodeNadir', 'node_nadir'], ['PassPeak', 'pass_peak'], ['PassNadir', 'pass_nadir']];
		var table = $('<table>');
		rows.forEach(function (row) {
			table.append($('<tr class="datarow">').append($('<td>').text(__(row[0])))
				.append($('<td>').append($('<span>').addClass('sn-' + row[1]))));
		});
		el.append(table);
		list.append(el);

		var model = new nodeModel();
		model.canvas = canvas[0];
		model.setup(canvas[0]);
		return {model: model, el: el};
	}

	function updateCard(card, node) {
		var model = card.model;
		var rssi = node.frequency ? node.rssi : 0;
		model.enter_at_level = node.enter_at;
		model.exit_at_level = node.exit_at;
		model.node_peak_rssi = node.node_peak;
		model.node_nadir_rssi = node.node_nadir;
		model.updateThresholds();

		card.el.find('.fr').html(node.frequency ? escapeText(node.frequency) : escapeText(__('Disabled')));
		['rssi', 'enter_at', 'exit_at', 'node_peak', 'node_nadir', 'pass_peak', 'pass_nadir'].forEach(function (key) {
			card.el.find('.sn-' + key).text(key === 'rssi' ? rssi : node[key]);
		});
		card.el.find('.crossing').toggleClass('is-crossing', !!node.crossing)
			.text(node.crossing ? __('Crossing') : __('Clear'));

		// same scaling as the Sensor Tuning graphs
		model.graph.options.maxValue = Math.max(rssi, node.node_peak + 1, node.enter_at + 10);
		model.graph.options.minValue = Math.max(0, Math.min(rssi, node.node_nadir - 1, node.exit_at - 10));
		if (!model.graphing && rssi) {
			model.graphing = true;
			model.graph.options.maxValue = rssi + 100;
			model.graph.options.minValue = Math.max(0, rssi - 10);
		}
		if (model.graphing) {
			var now = new Date().getTime();
			model.series.append(now, rssi);
			model.crossingSeries.append(now, node.crossing ? 500 : -10);
		}
	}

	socket.on('split_nodes_rssi', function (msg) {
		var shown = {};
		(msg.slots || []).forEach(function (slotData) {
			var slot = slotData.slot;
			if (slotPorts[slot] !== slotData.port) {
				removeSlot(slot);  // different board: its node count may differ
				slotPorts[slot] = slotData.port;
			}
			var list = slotList(slot);
			if (!list) {
				return;
			}
			shown[slot] = true;
			slotData.nodes.forEach(function (node, idx) {
				var key = slot + '-' + idx;
				if (!cards[key] || !$.contains(document, cards[key].el[0])) {
					cards[key] = makeCard(list, slot, node);
				}
				updateCard(cards[key], node);
			});
		});
		var cols = Math.max(1, Math.max.apply(null, (msg.slots || []).map(function (slotData) {
			return slotData.nodes.length;
		}).concat([0])));
		$('li.split-nodes-graphs .node-list').each(function () {
			this.style.setProperty('--split-cols', cols);
		});
		(msg.all_slots || []).forEach(function (slot) {
			if (!shown[slot]) {
				removeSlot(slot);  // closed or not connected
				delete slotPorts[slot];
			}
		});
	});
});
